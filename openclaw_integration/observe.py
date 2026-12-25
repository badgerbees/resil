"""Emit gate changes from the unchanged trusted verifier inside Docker."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time


GATES = ("lint", "simulation", "coverage", "formal", "synthesis")


def emit(kind, value):
    event = {kind: value}
    if kind == "gates":
        event["timestamp"] = time()
    print(json.dumps(event), flush=True)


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
        if block == "manchester_codec":
            from env.verifier import TARGET, verify
            if mode == "clone":
                codec = Path("/candidate/manchester_codec.sv")
                evidence = Path("/evidence")
                replay = TARGET / "spec/manchester_codec/fixtures/reset_recovery.json"
                return watch(verify, codec, extra_fixtures=(replay,),
                             reference=json.loads((evidence / "reference.json").read_text(encoding="utf-8")),
                             formal_model=(evidence / "reference.il").read_text(encoding="utf-8"))
            return watch(verify, TARGET / "rtl" / f"{block}.sv")
        from env import controller_verifier
        if block == controller_verifier.TOP:
            return {"gates": watch(controller_verifier.verify_controller, None)}
        return {"gates": watch(controller_verifier.verify_block, block)}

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
