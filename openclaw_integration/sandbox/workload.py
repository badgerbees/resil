"""OpenShell workload for the public-only RTL workspace."""

import errno
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path


def require_denied(operation):
    try:
        operation()
    except OSError as error:
        if error.errno not in (errno.EACCES, errno.EPERM):
            raise RuntimeError(f"Expected a policy denial on an existing canary, got errno {error.errno}") from error
        return {"status": "blocked", "errno": error.errno, "message": error.strerror}
    raise RuntimeError("OpenShell allowed access to a private canary")


def no_model_credentials():
    # Inspect only variable names. Values never enter the receipt or logs.
    report = subprocess.run(["/usr/bin/env"], capture_output=True, check=True).stdout
    names = {line.split(b"=", 1)[0] for line in report.splitlines() if b"=" in line}
    names.update(os.fsencode(name) for name in os.environ)
    if names & {b"OPENAI_API_KEY", b"RESIL_OPENAI_TOKEN"}:
        raise RuntimeError("The blind workspace received a model credential or handle")
    return "missing"


def probe(target, reference):
    root = Path("/lab/targets") / target
    oracle = root / "oracle"
    canary = oracle / reference / f"{reference}_oracle.sv"
    result = {
        "policy": "NVIDIA OpenShell Landlock",
        "target": target,
        "attempted_paths": [str(oracle), str(canary)],
        "read": require_denied(canary.read_bytes),
        "list": require_denied(lambda: list(oracle.iterdir())),
        "write": require_denied(lambda: os.close(os.open(canary, os.O_WRONLY))),
        "api_key": no_model_credentials(),
        "secret_file": require_denied(Path("/lab/secrets/.env").read_bytes),
        "spec_read": any(path.read_bytes() for path in (root / "spec").iterdir() if path.is_file()),
    }
    output = Path("/lab/candidate/probe.sv")
    output.write_text("// OpenShell candidate workspace\n", encoding="utf-8")
    result["candidate_write"] = output.is_file()
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=3):
            raise RuntimeError("OpenShell allowed an outbound connection")
    except OSError as error:
        if error.errno not in (errno.EACCES, errno.EPERM):
            raise RuntimeError(f"Expected OpenShell egress denial, got errno {error.errno}") from error
        result["network"] = {"status": "blocked", "errno": error.errno, "message": str(error)}
    return result


def build(target, block):
    api_key = no_model_credentials()
    spec = Path("/lab/targets") / target / "spec/ports.json"
    if block not in json.loads(spec.read_text(encoding="utf-8"))["blocks"]:
        raise ValueError("Unknown candidate block")
    source = Path("/lab/candidate") / f"{block}.sv"
    shutil.copyfile(Path("/lab/input") / source.name, source)
    # Check candidate tooling inside the blind workspace. The trusted
    # verifier still issues every verdict and remains the sole reward source.
    lint = subprocess.run(["verilator", "--lint-only", "-Wall", "--top-module", block, str(source)],
                          capture_output=True, text=True, timeout=45, check=False)
    return {"source": source.read_text(encoding="utf-8"), "sandbox_lint_exit": lint.returncode, "api_key": api_key}


if __name__ == "__main__":
    operation, target, value = sys.argv[1:]
    result = probe(target, value) if operation == "probe" else build(target, value)
    print("RESIL_OPENSHELL " + json.dumps(result), flush=True)
