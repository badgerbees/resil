"""Run the same instruction-sequence check for baseline or live RTL."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from cocotb_tools.check_results import get_results
from cocotb_tools.runner import get_runner

from env.verifier import _lint
from targets.z80_slice.bench import BLOCKS, TARGET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-results", type=Path)
    args = parser.parse_args()
    sources = ([args.live_results.resolve() / name / f"{name}.sv" for name in BLOCKS] if args.live_results
               else [TARGET / "rtl" / f"{name}.sv" for name in BLOCKS])
    sources.append(TARGET / "rtl" / "z80_slice_top.sv")
    with TemporaryDirectory(prefix="resil-z80-integration-") as temp:
        work = Path(temp)
        lint = _lint(sources, "z80_slice_top", work)
        if lint["status"] != "pass":
            raise RuntimeError("\n".join(lint["diagnostics"]))
        runner = get_runner("verilator")
        runner.build(sources=sources, hdl_toplevel="z80_slice_top", build_dir=work / "build",
                     timescale=("1ns", "1ps"), log_file=work / "build.log")
        result = runner.test(hdl_toplevel="z80_slice_top", test_module="targets.z80_slice.tests.smoke", test_dir=work,
                             seed=80, log_file=work / "test.log")
        if get_results(result) != (1, 0):
            raise RuntimeError((work / "test.log").read_text())
        print("Z80 smoke passed. Eleven instructions retired with the expected PC, accumulator, and flags.")


if __name__ == "__main__":
    main()
