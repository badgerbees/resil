"""Trusted, single-request workload in a provider-attached OpenShell sandbox."""

import json
import os
import re
import subprocess
import sys


TRANSPORT = "/opt/resil-model/transport"
URL = "https://api.openai.com/v1/"
ENDPOINTS = {"responses", "responses/input_tokens"}


def model_handle():
    placeholder = os.environ.pop("RESIL_OPENAI_TOKEN", "")
    if "OPENAI_API_KEY" in os.environ or not re.fullmatch(r"openshell:resolve:env:[A-Za-z0-9_.:-]+", placeholder):
        raise RuntimeError("Expected an OpenShell-issued credential handle")
    return placeholder


def request(endpoint):
    authorization = f'header = "Authorization: Bearer {model_handle()}"\n'
    result = subprocess.run(
        [TRANSPORT, "-q", "--config", "-", "--silent", "--show-error",
         "--max-time", "110", "--write-out", "\n%{http_code}", "--request", "POST",
         "--header", "Content-Type: application/json", "--data-binary", "@/lab/input/request.json", URL + endpoint],
        input=authorization, capture_output=True, text=True, encoding="utf-8", timeout=115, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Model broker transport failed (curl exit {result.returncode})")
    body, code = result.stdout.rsplit("\n", 1)
    if code != "200":
        # Return diagnostics without requests, credentials, or upstream bodies.
        try:
            info = json.loads(body).get("error")
            tag = (info.get("code") or info.get("type")) if isinstance(info, dict) else info
        except (ValueError, AttributeError):
            tag = None
        reason = f" ({tag})" if isinstance(tag, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", tag) else ""
        raise RuntimeError(f"Model broker returned HTTP {code}{reason}")
    return {"broker": "openshell_provider", "placeholder_only": True, "response": json.loads(body)}


def fence():
    model_handle()
    # Use the same host, path and method as the broker, with no auth material.
    # The ordinary curl executable must fail even on the approved endpoint.
    denied = subprocess.run(
        ["/usr/bin/curl", "-q", "--silent", "--max-time", "8", "--write-out", "%{http_code}",
         "--output", "/dev/null", "--request", "POST", URL + "responses"],
        capture_output=True, text=True, timeout=10, check=False,
    )
    if denied.returncode == 0 and denied.stdout != "403":
        raise RuntimeError("The unapproved executable reached the model endpoint")
    # The approved executable must still be denied on another model API path.
    wrong_path = subprocess.run(
        [TRANSPORT, "-q", "--silent", "--max-time", "8", "--write-out", "%{http_code}",
         "--output", "/dev/null", "--request", "GET", URL + "models"],
        capture_output=True, text=True, timeout=10, check=False,
    )
    if wrong_path.returncode or wrong_path.stdout != "403":
        raise RuntimeError("The approved executable did not receive the expected REST policy denial")
    return {"placeholder_only": True, "binary_fence": "blocked", "path_fence": "blocked"}


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "fence":
        result = fence()
    elif action in ENDPOINTS:
        result = request(action)
    else:
        raise SystemExit("Invalid model broker operation")
    print("RESIL_OPENSHELL " + json.dumps(result), flush=True)
