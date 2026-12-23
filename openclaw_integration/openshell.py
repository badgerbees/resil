"""Run public-only candidate workspaces via the NVIDIA OpenShell CLI."""

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


SANDBOX = Path(__file__).resolve().parent / "sandbox"
POLICY = SANDBOX / "resil_cleanroom_policy.yaml"
CLIENT = SANDBOX.parent / ".state/openshell-client/openshell"
GATEWAY = "resil-openshell-gateway-1"
ENDPOINT = "http://127.0.0.1:17688"
MARKER = "RESIL_OPENSHELL "
CLIENT_IMAGE = "resil-openshell-client:0.1.12"


def cli(*args, timeout=120, secret=None):
    if not CLIENT.is_file():
        raise RuntimeError("Run sandbox/setup_openshell.ps1 to install NVIDIA OpenShell")
    before, separator, workload = list(args), [], []
    if "--" in before:
        split = before.index("--")
        before, separator, workload = before[:split], ["--"], before[split + 1:]
    env_setup = 'IFS= read -r RESIL_OPENAI_TOKEN; export RESIL_OPENAI_TOKEN; ' if secret else ''
    process = subprocess.run(
        ["docker", "run", "--rm", *(["-i"] if secret else []), "--network", f"container:{GATEWAY}",
         "--mount", f"type=bind,source={CLIENT},target=/client/openshell,readonly",
         "--mount", f"type=bind,source={SANDBOX},target=/policy,readonly",
         "--entrypoint", "/bin/sh", CLIENT_IMAGE, "-ec",
         env_setup + 'cp /client/openshell /tmp/openshell; chmod +x /tmp/openshell; exec /tmp/openshell "$@"',
         "openshell", *before, "--gateway-endpoint", ENDPOINT, "--color", "never", *separator, *workload],
        input=(secret + "\n").encode("utf-8") if secret else None,
        capture_output=True, timeout=timeout, check=False,
    )
    return subprocess.CompletedProcess(process.args, process.returncode,
                                       process.stdout.decode("utf-8", "replace"),
                                       process.stderr.decode("utf-8", "replace"))


def launch(name, image, policy, command, *, provider=None, timeout=120):
    attachment = ["--provider", provider] if provider else []
    return cli("sandbox", "create", "--name", name, "--from", image, "--no-tty",
               "--no-auto-providers", "--timeout", "60", "--policy", f"/policy/{policy}",
               *attachment, "--", *command, timeout=timeout)


def result_from(process):
    for line in process.stdout.splitlines():
        if line.startswith(MARKER):
            return json.loads(line.removeprefix(MARKER))
    return {}


def run(root, target, operation, block, audit_path, source=None):
    name = f"resil-{operation[0]}-{uuid4().hex[:10]}"
    image = f"resil-openshell-workload:{name}"
    with TemporaryDirectory(prefix="resil-openshell-") as tmp:
        context = Path(tmp)
        stage = context / "payload"
        public = stage / "targets" / target / "spec"
        public.mkdir(parents=True)
        spec = root / "targets" / target / "spec"
        if target == "mil_std_1553b":
            shutil.copyfile(spec / "manchester_codec/port_spec.md", public / "port_spec.md")
        else:
            for file in ("port_spec.md", "ports.json"):
                shutil.copyfile(spec / file, public / file)

        # This readable, synthetic file sits at the exact path the policy must
        # deny. Real oracle material is never sent to the sandbox or its image.
        oracle = public.parent / "oracle" / block
        if operation == "probe":
            oracle.mkdir(parents=True)
            (oracle / f"{block}_oracle.sv").write_text("// synthetic boundary canary\n", encoding="utf-8")
            secrets = stage / "secrets"
            secrets.mkdir()
            (secrets / ".env").write_text("synthetic must remain inaccessible\n", encoding="utf-8")
        runner = stage / "runner"
        runner.mkdir()
        shutil.copyfile(SANDBOX / "workload.py", runner / "workload.py")
        incoming = stage / "input"
        incoming.mkdir()
        if source is not None:
            (incoming / f"{block}.sv").write_text(source, encoding="utf-8", newline="\n")

        (context / "Dockerfile").write_text(
            "FROM resil:phase1\nCOPY payload/ /lab/\n"
            "RUN install -d -m 0755 -o 1000 -g 1000 /lab/candidate\n"
            "USER 1000:1000\nWORKDIR /lab/candidate\n",
            encoding="utf-8",
        )
        build = subprocess.run(["docker", "build", "--quiet", "--network", "none", "-t", image, str(context)],
                               capture_output=True, encoding="utf-8", timeout=120, check=False)
        if build.returncode:
            raise RuntimeError(f"OpenShell workload image build failed: {build.stderr.strip()}")
        try:
            status = launch(name, image, POLICY.name,
                            ["/opt/resil-venv/bin/python", "/lab/runner/workload.py", operation, target, block])
            receipt = result_from(status)
            run_log = status.stderr.strip()
            if not status.returncode and receipt:
                if operation == "probe":
                    run_log += "\n" + status.stdout.strip()
                    logs = cli("logs", "--source", "sandbox", name, timeout=20)
                    run_log += "\n" + logs.stdout.strip()
                else:
                    public = {key: value for key, value in receipt.items() if key != "source"}
                    run_log += f"\nOpenShell sandbox {name}\n{MARKER}{json.dumps(public)}"
            else:
                run_log += "\n" + status.stdout.strip()
            audit_path.write_text(run_log.strip() + "\n", encoding="utf-8")
            if status.returncode or not receipt:
                raise RuntimeError(f"OpenShell {operation} failed. See {audit_path}\n{run_log[-600:]}")
            receipt["sandbox"] = name
            if operation == "probe":
                from openclaw_integration.verify_policy import prove_effective
                receipt["proof"] = prove_effective(name, audit_path.parent)
            return receipt
        finally:
            try:
                cli("sandbox", "delete", name, timeout=30)
            finally:
                subprocess.run(["docker", "image", "rm", image], capture_output=True, timeout=30, check=False)


def probe(root, target, output):
    block = {"z80_slice": "z80_alu", "arinc_429": "arinc429_tx", "mil_std_1553b": "manchester_codec"}[target]
    audit = run(root, target, "probe", block, output / "openshell-probe.log")
    if not audit.get("spec_read") or not audit.get("candidate_write") or audit["network"]["status"] != "blocked":
        raise RuntimeError("OpenShell audit did not verify permitted I/O and blocked egress")
    (output / "boundary.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return audit


def build_candidate(root, target, block, source, destination, log):
    result = run(root, target, "build", block, log, source)
    # Grading consumes the exact candidate emitted inside the OpenShell
    # workspace, and never opens private reference source while there.
    if result.get("source") != source.replace("\r\n", "\n"):
        raise RuntimeError("OpenShell candidate handoff changed the proposed RTL")
    destination.write_text(result["source"], encoding="utf-8", newline="\n")
    return {"sandbox": result["sandbox"], "lint_exit": result["sandbox_lint_exit"],
            "api_key": result["api_key"], "log": log.name}
