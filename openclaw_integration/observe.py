"""Emit gate changes from the unchanged trusted verifier inside Docker."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


GATES = ("lint", "simulation", "coverage", "formal", "synthesis")


def emit(kind, value):
    print(json.dumps({kind: value}), flush=True)


def watch(function, *args, **kwargs):
    previous = None

    def local(frame, event, unused_arg):
        nonlocal previous
        gates = frame.f_locals.get("gates")
        if event in ("line", "return") and isinstance(gates, dict) and set(GATES) <= gates.keys():
            matrix = {name: gates[name]["status"] for name in GATES}
            if matrix != previous:
                emit("gates", matrix)
                previous = matrix
        return local

    def trace(frame, event, unused_arg):
        if event == "call" and frame.f_code is function.__code__:
            return local
        return None

    sys.settrace(trace)
    try:
        return function(*args, **kwargs)
    finally:
        sys.settrace(None)


def execute(target, block, mode):
    if target == "mil_std_1553b":
        from env import phase5
        if block == "manchester_codec":
            from env.verifier import verify
            return watch(verify, phase5.RTL / f"{block}.sv")
        if block == phase5.TOP:
            return {"gates": watch(phase5.verify_controller, None)}
        return {"gates": watch(phase5.verify_block, block)}

    if target == "z80_slice":
        from targets.z80_slice import bench
    else:
        from targets.arinc_429 import bench
    with TemporaryDirectory() as directory:
        work = Path(directory)
        if mode == "capture":
            # This travels only over the trusted worker pipe.
            return bench.capture(block, work)
        if mode == "live":
            bundle = json.loads(Path("/evidence/reference.json").read_text(encoding="utf-8"))
            return watch(bench.verify, block, Path(f"/candidate/{block}.sv"), work, bundle)
        args = {"use_witness": True} if target == "arinc_429" else {}
        return watch(bench.verify, block, bench.TARGET / "rtl" / f"{block}.sv", work, **args)


if __name__ == "__main__":
    emit("result", execute(*sys.argv[1:]))
