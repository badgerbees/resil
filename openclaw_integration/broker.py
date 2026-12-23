"""Trusted OpenShell model broker and ReSil router transport."""

import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agents.router import ProviderError
from openclaw_integration import openshell


PROVIDER = "resil-openai"
POLICY = "broker_policy.yaml"
PROFILE = "/policy/openai_profile.yaml"


def configure(load_key, *, refresh=False):
    existing = openshell.cli("profile", "export", PROVIDER, "--output", "json")
    if existing.returncode:
        imported = openshell.cli("profile", "import", "--file", PROFILE)
        if imported.returncode:
            raise RuntimeError("OpenShell could not import the ReSil provider profile: " + imported.stderr.strip())
    else:
        profile = json.loads(existing.stdout)
        if profile.get("endpoints") or profile.get("binaries"):
            raise RuntimeError("The installed ReSil provider profile must be endpointless and grant no binaries")
    current = openshell.cli("provider", "get", PROVIDER)
    if current.returncode == 0 and not refresh:
        return "OpenShell provider resil-openai is already configured."
    value = load_key()
    if not value or any(character.isspace() for character in value):
        raise RuntimeError("Set the ReSil OpenAI key before provisioning the broker")
    action = ["update", PROVIDER] if current.returncode == 0 else ["create", "--name", PROVIDER, "--type", PROVIDER]
    result = openshell.cli("provider", *action, "--from-existing", secret=value)
    if result.returncode:
        raise RuntimeError("OpenShell failed to provision resil-openai. Check the gateway's provider configuration.")
    return "OpenShell provider resil-openai configured. Candidate sandboxes have no provider attachment."


def request(endpoint, payload, evidence):
    name = f"resil-m-{uuid4().hex[:10]}"
    image = f"resil-openshell-workload:{name}"
    with TemporaryDirectory(prefix="resil-broker-") as folder:
        work = Path(folder)
        (work / "request.json").write_text(json.dumps(payload), encoding="utf-8")
        (work / "model_request.py").write_bytes((openshell.SANDBOX / "model_request.py").read_bytes())
        (work / "Dockerfile").write_text(
            f"FROM {openshell.CLIENT_IMAGE}\n"
            "RUN install -D -m 0755 /usr/bin/curl /opt/resil-model/transport"
            " && install -d -m 0755 -o 1000 -g 1000 /lab/work\n"
            "COPY model_request.py /lab/runner/model_request.py\n"
            "COPY request.json /lab/input/request.json\n"
            "USER 1000:1000\nWORKDIR /lab/work\n",
            encoding="utf-8",
        )
        build = subprocess.run(["docker", "build", "--quiet", "--network", "none", "-t", image, str(work)],
                               capture_output=True, timeout=120, check=False)
        if build.returncode:
            raise ProviderError("Could not build the isolated OpenShell model broker")
        try:
            launch = openshell.launch(name, image, POLICY, ["/usr/bin/python3", "/lab/runner/model_request.py", endpoint],
                                      provider=PROVIDER, timeout=190)
            result = openshell.result_from(launch)
            if endpoint == "fence" or launch.returncode:
                native = openshell.cli("logs", "--source", "sandbox", name, timeout=25)
                evidence.with_suffix(".log").write_text(native.stdout, encoding="utf-8")
            if launch.returncode or not result.get("placeholder_only"):
                # The trusted workload prints only fixed exception text and status codes.
                reason = next((line.strip() for line in reversed(launch.stderr.splitlines() +
                                                                 launch.stdout.splitlines())
                               if line.startswith(("RuntimeError:", "Error:"))), "")
                raise ProviderError(f"OpenShell model broker failed for {endpoint}. {reason}".strip())
            if endpoint == "fence":
                if (native.returncode or "DENIED /usr/bin/curl(" not in native.stdout
                        or "DENIED GET https://api.openai.com/v1/models" not in native.stdout):
                    raise ProviderError("OpenShell did not audit both the binary and REST path denials")
            public = {field: value for field, value in result.items() if field != "response"}
            evidence.write_text(json.dumps({"sandbox": name, "operation": endpoint, **public}, indent=2) + "\n",
                                encoding="utf-8")
            return result.get("response")
        finally:
            try:
                openshell.cli("sandbox", "delete", name, timeout=30)
            finally:
                subprocess.run(["docker", "image", "rm", image], capture_output=True, timeout=30, check=False)


class Transport:
    """ReSil's unchanged router calls the isolated provider through this interface."""

    brokered = True

    def __init__(self, output):
        self.output = Path(output)

    def _post(self, endpoint, payload):
        evidence = self.output / f"model-{uuid4().hex[:10]}.json"
        return request(endpoint, payload, evidence)

    def count(self, payload):
        return self._post("responses/input_tokens", {"model": payload["model"], "input": payload["input"]})["input_tokens"]

    def create(self, payload):
        return self._post("responses", payload)
