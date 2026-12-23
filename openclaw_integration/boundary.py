"""Trusted, network-disabled ReSil reference capture and grading jobs."""

import json
import subprocess
from pathlib import Path
from threading import Timer

import sentry_tracing

IMAGE = "resil:phase1"


def docker(mounts, args):
    command = ["docker", "run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,exec", "-e", "CCACHE_DISABLE=1",
               "-e", "PYTHONDONTWRITEBYTECODE=1"]
    for source, target, writable in mounts:
        command += ["--mount", f"type=bind,source={source},target={target}" + ("" if writable else ",readonly")]
    return [*command, IMAGE, "python", *args]


def collect(command, on_event, timeout=280):
    with subprocess.Popen(command, text=True, encoding="utf-8", stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        timer = Timer(timeout, process.kill)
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


def grade(root, here, target, block, candidate, bundle, on_event=None, *, attempt=None):
    mode = "live" if candidate else "offline"
    with sentry_tracing.gate_spans(block, attempt) as trace:
        def observe(event):
            trace(event)
            if on_event is not None:
                on_event(event)

        return invoke(root, here, target, block, mode, observe, candidate, bundle)
