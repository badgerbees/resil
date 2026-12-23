"""Validate and prove the candidate policy against its independent boundary."""

import json
import subprocess

from openclaw_integration.openshell import CLIENT, CLIENT_IMAGE, POLICY, SANDBOX, cli


PROVER = CLIENT.with_name("openshell-prover")
BOUNDARY = SANDBOX / "cleanroom_boundary.yaml"
DOMAINS = {"filesystem", "network_l4", "network_rest", "process", "landlock"}


def prove(policy=POLICY):
    if not PROVER.is_file():
        raise RuntimeError("Install the matching openshell-prover with sandbox/setup_openshell.ps1")
    mounts = [(PROVER, "/check/openshell-prover"), (policy.resolve(), "/check/candidate.yaml"),
              (BOUNDARY, "/check/boundary.yaml")]
    command = ["docker", "run", "--rm", "--network", "none"]
    for source, target in mounts:
        command += ["--mount", f"type=bind,source={source},target={target},readonly"]
    command += ["--entrypoint", "/bin/sh", CLIENT_IMAGE, "-ec",
                "cp /check/openshell-prover /tmp/prover; chmod +x /tmp/prover; "
                "exec /tmp/prover check /check/candidate.yaml --boundary /check/boundary.yaml --output json"]
    result = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=45, check=False)
    try:
        verdict = json.loads(result.stdout)
    except ValueError:
        raise RuntimeError(f"openshell-prover did not return a receipt (exit {result.returncode})") from None
    if result.returncode or verdict.get("result") != "within_boundary":
        raise RuntimeError(f"openshell-prover rejected the policy: {verdict.get('result')} "
                           f"({verdict.get('reason_code')})")
    if not DOMAINS <= set(verdict.get("coverage", {}).get("domains", ())):
        raise RuntimeError("openshell-prover did not cover all required policy domains")
    return verdict


def prove_effective(name, output):
    result = cli("sandbox", "get", name, "--policy-only", timeout=25)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError("Could not export the candidate sandbox's effective OpenShell policy")
    effective = output / "effective-cleanroom.yaml"
    effective.write_text(result.stdout, encoding="utf-8")
    verdict = prove(effective)
    (output / "openshell-proof.json").write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    return verdict


def show(verdict):
    return f"openshell-prover: {verdict['result']} ({', '.join(verdict['coverage']['domains'])})"


if __name__ == "__main__":
    print(show(prove()))
