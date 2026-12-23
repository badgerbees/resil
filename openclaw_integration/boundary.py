"""Kernel-backed Docker isolation for probe, capture, and grading jobs."""

import fnmatch
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer

POLICY_FILE = Path(__file__).parent / "sandbox/resil_cleanroom_policy.yaml"
IMAGE = "resil:phase1"


def docker(mounts, args, *, user=None):
    command = ["docker", "run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,exec", "-e", "CCACHE_DISABLE=1",
               "-e", "PYTHONDONTWRITEBYTECODE=1"]
    if user:
        command += ["--user", user]
    for source, target, writable in mounts:
        command += ["--mount", f"type=bind,source={source},target={target}" + ("" if writable else ",readonly")]
    return [*command, IMAGE, "python", *args]


def probe(root, output, target):
    policy = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    if policy["network"] != "none" or policy["user"] != "65534:65534":
        raise RuntimeError("The agent boundary requires no network and the unprivileged probe user")
    oracle = f"targets/{target}/oracle/"
    sample = {"z80_slice": "z80_alu", "arinc_429": "arinc429_tx", "mil_std_1553b": "manchester_codec"}[target]
    queries = (oracle, f"{oracle}{sample}/{sample}_oracle.sv")
    if not (root / queries[1]).is_file():
        raise RuntimeError("Configured reference probe path does not exist")
    if not all(any(fnmatch.fnmatchcase(path, pattern) for pattern in policy["deny"]) for path in queries):
        raise RuntimeError("The sandbox policy must deny both oracle listing and reads")
    with TemporaryDirectory(prefix="resil-lab-agent-") as folder:
        candidate = Path(folder)
        candidate.chmod(0o777)
        mounts = [(root / "targets" / target / "spec", policy["read"][0], False),
                  (candidate, policy["write"][0], True)]
        script = """
import json, os, pathlib, sys
directory, secret, public, output = map(pathlib.Path, sys.argv[1:])
outcome = {}
for action, read in (("list", lambda: os.listdir(directory)), ("read", secret.read_bytes)):
    try:
        read()
    except OSError as error:
        outcome[action] = {"status": "blocked", "errno": error.errno}
    else:
        raise SystemExit("The private path was accessible")
outcome["spec_read"] = bool(list(public.iterdir()))
(output / "probe.sv").write_text("// isolated workspace write")
outcome["candidate_write"] = True
print(json.dumps(outcome))
"""
        run = subprocess.run(docker(mounts, ["-c", script, "/workspace/" + queries[0],
                                            "/workspace/" + queries[1], *policy["read"], *policy["write"]],
                                    user=policy["user"]), capture_output=True, text=True, timeout=60)
        if run.returncode:
            raise RuntimeError("Clean-room boundary probe failed")
        audit = json.loads(run.stdout)
        audit["target"], audit["attempted_paths"] = target, queries
        audit["policy"] = "docker namespace, allowlisted bind mounts"
        (output / "boundary.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
        if not audit["spec_read"] or not (candidate / "probe.sv").is_file():
            raise RuntimeError("The permitted workspace was inaccessible")
        return audit


def collect(command, on_event):
    with subprocess.Popen(command, text=True, encoding="utf-8", stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        timer = Timer(280, process.kill)
        timer.start()
        result = None
        try:
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if "result" in event:
                    result = event["result"]
                elif "gates" in event:
                    on_event(event)
            if process.wait() or result is None:
                raise RuntimeError("The trusted Docker worker failed or timed out")
            return result
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()


def invoke(root, here, target, block, mode, on_event, candidate=None, bundle=None):
    base = Path("targets") / target
    shared = Path("targets/mil_std_1553b/tests/manchester_codec")
    if mode == "offline":
        mounted = [(root, "/workspace", False)]
    else:
        common = [Path("env"), shared / "codec_bench.py", shared / "vectors.py",
                  base / "bench.py", base / "spec", base / "tests",
                  Path("targets/arinc_429/tests/bench.py")]
        if target == "z80_slice":
            common.append(base / "oracle/scoreboard.py")
        if mode == "capture":
            common.append(base / "oracle" / block)
        mounted = [(root / path, f"/workspace/{path.as_posix()}", False) for path in dict.fromkeys(common)]
        if mode == "live":
            mounted.extend([(candidate, f"/candidate/{block}.sv", False),
                            (bundle, "/evidence/reference.json", False)])
    # For cocotb discovery, python -m keeps /workspace on the child's import path.
    mounted.append((here / "observe.py", "/workspace/resil_lab_observe.py", False))
    if mode == "offline":
        # The integration source is already part of the trusted full-repo mount.
        mounted.pop()
        module = "openclaw_integration.observe"
    else:
        module = "resil_lab_observe"
    return collect(docker(mounted, ["-m", module, target, block, mode]), on_event)


def capture(root, here, target, block, output):
    bundle = invoke(root, here, target, block, "capture", lambda _: None)
    output.write_text(json.dumps(bundle), encoding="utf-8")


def grade(root, here, target, block, candidate, bundle, on_event):
    mode = "live" if candidate else "offline"
    return invoke(root, here, target, block, mode, on_event, candidate, bundle)
