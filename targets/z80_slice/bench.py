"""Five-gate Z80 adapter. The shared verification and reward policies are reused."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from env.cex_slicer import slice_counterexample, slice_formal_vcd
from env.verifier import _coverage, _lint, _run, _synthesize
from targets.z80_slice.tests.vectors import REPLAYS


TARGET = Path(__file__).resolve().parent
CONTRACT = json.loads((TARGET / "spec" / "ports.json").read_text(encoding="utf-8"))
BLOCKS = CONTRACT["blocks"]
GATES = ("lint", "simulation", "coverage", "formal", "synthesis")
DEPTH = 6


def simulate(source, work, vectors, outputs, reference=None):
    from cocotb_tools.check_results import get_results
    from cocotb_tools.runner import get_runner

    work.mkdir()
    (work / "vectors.json").write_text(json.dumps({"vectors": vectors, "outputs": list(outputs), "reference": reference}))
    runner = get_runner("verilator")
    runner.build(sources=[source], hdl_toplevel=source.stem, timescale=("1ns", "1ps"), build_dir=work / "build",
                 build_args=["--coverage"] if reference is not None else [], log_file=work / "build.log")
    result = runner.test(hdl_toplevel=source.stem, test_module="targets.z80_slice.oracle.scoreboard", test_dir=work,
                         seed=80, extra_env={"RESIL_SIM_INPUT": str(work / "vectors.json"),
                                             "RESIL_SIM_RESULT": str(work / "result.json")}, log_file=work / "test.log")
    if get_results(result) != (1, 0) or not (work / "result.json").is_file():
        raise RuntimeError("The trusted scoreboard did not complete")
    return json.loads((work / "result.json").read_text())


def vector_id(vectors):
    return hashlib.sha256(json.dumps(vectors, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def capture(block, work):
    oracle = TARGET / "oracle" / block / f"{block}_oracle.sv"
    vectors, checks, _ = REPLAYS[block]()
    samples = simulate(oracle, work / "probe", vectors, BLOCKS[block]["outputs"])["observed"]
    if len(samples) != len(vectors):
        raise RuntimeError("Oracle did not sample every cycle")
    for edge, expected in checks.items():
        if any(samples[edge][pin] != value for pin, value in expected.items()):
            raise RuntimeError(f"Reference disagreed with an independent checkpoint at cycle {edge}")
    shutil.copyfile(oracle, work / "oracle.sv")
    command = f"read_verilog -sv oracle.sv; hierarchy -check -top {oracle.stem}; proc; opt; write_rtlil reference.il"
    if _run(["yosys", "-Q", "-T", "-q", "-p", command], work).returncode:
        raise RuntimeError("Trusted reference compilation failed")
    return {"block": block, "vector_sha256": vector_id(vectors), "samples": samples,
            "model": (work / "reference.il").read_text(encoding="utf-8")}


def wire(pin, width):
    return f"wire [{width - 1}:0] {pin}" if width > 1 else f"wire {pin}"


COVERS = {
    "z80_alu": {"signed_overflow": "past_rst && observed_flags[7] && observed_flags[2] && !observed_flags[1]",
                "borrow": "past_rst && observed_flags[1] && observed_flags[0]",
                "logic_zero_even": "past_rst && observed_flags == 8'h54"},
    "z80_regs": {"pair_written": "past_rst && observed_pair_data == 16'h1234",
                 "accumulator_written": "past_rst && observed_accumulator == 8'ha5",
                 "flags_written": "past_rst && observed_flags == 8'hd7"},
    "z80_decoder": {"jp": "past_rst && observed_kind == 5 && observed_length == 3",
                    "compare": "past_rst && observed_kind == 4 && observed_alu_op == 7",
                    "ld_imm": "past_rst && observed_kind == 3 && observed_length == 2"},
}


def formal(block, candidate, model, work):
    work.mkdir()
    shutil.copyfile(candidate, work / candidate.name)
    (work / "reference.il").write_text(model, encoding="utf-8")
    inputs = BLOCKS[block]["inputs"]
    outputs = BLOCKS[block]["outputs"]
    ports = ", ".join("input " + wire(pin, width) for pin, width in inputs.items())
    input_bindings = ", ".join(f".{pin}" for pin in inputs)
    instances = []
    for side, module in (("expected", block + "_oracle"), ("observed", block)):
        instances.extend(wire(f"{side}_{pin}", width) + ";" for pin, width in outputs.items())
        output_bindings = ", ".join(f".{pin}({side}_{pin})" for pin in outputs)
        instances.append(f"{module} {side}_dut({input_bindings}, {output_bindings});")
    assertions = [f"assert (expected_{pin} == observed_{pin});" for pin in outputs]
    covers = [f"{name}: cover ({expr});" for name, expr in COVERS[block].items()]
    (work / "miter.sv").write_text("\n".join([
        f"module z80_miter({ports});", *instances, "reg started = 0, past_rst = 0;", "always @(posedge clk) begin",
        "    started <= 1;", "    past_rst <= rst_n;", "    if (!started) assume (!rst_n);",
        "    if (started) begin", *assertions, "    end", "`ifdef Z80_COVER", *covers,
        "`endif", "end", "endmodule", "",
    ]))
    (work / "target.sby").write_text(f"""[tasks]
bmc
cover
[options]
bmc: mode bmc
cover: mode cover
depth {DEPTH}
timeout 35
[engines]
smtbmc --unroll z3
[script]
read_rtlil reference.il
bmc: read_verilog -formal -sv {candidate.name} miter.sv
cover: read_verilog -formal -sv -D Z80_COVER {candidate.name} miter.sv
prep -top z80_miter -flatten
memory_map
opt
[files]
reference.il
{candidate.name}
miter.sv
""")
    process = _run(["sby", "target.sby"], work)
    verdict = {"status": "fail", "depth": DEPTH, "scope": "Bounded port equivalence after synchronous reset"}
    for task in ("bmc", "cover"):
        state = work / f"target_{task}" / "status"
        verdict[task] = {"status": state.read_text().split()[0].lower() if state.is_file() else "error",
                         "engine": "smtbmc --unroll z3"}
    if verdict["cover"]["status"] == "pass":
        verdict["cover"]["reached"] = sorted(COVERS[block])
    if process.returncode == 0 and all(verdict[task]["status"] == "pass" for task in ("bmc", "cover")):
        verdict["status"] = "pass"
    elif any(verdict[task]["status"] == "error" for task in ("bmc", "cover")):
        pattern = rf"{re.escape(candidate.name)}:\d+: ERROR: [^\r\n]+"
        diagnostics = list(dict.fromkeys(re.findall(pattern, process.stdout + process.stderr)))
        if diagnostics:
            verdict["diagnostics"] = diagnostics[:5]
    diff = signature = None
    if verdict["bmc"]["status"] == "fail":
        traces = sorted((work / "target_bmc").glob("engine_*/trace.vcd"))
        if traces:
            diff, signature = slice_formal_vcd(traces[0], miter="z80_miter",
                                               inputs=tuple(pin for pin in inputs if pin != "clk"),
                                               outputs=tuple(outputs))
    return verdict, diff, signature


def verify(block, candidate, work, bundle=None):
    gates = {name: {"status": "skipped"} for name in GATES}
    result = {"target": CONTRACT["target"], "block": block, "reference": CONTRACT["reference"],
              "status": "fail", "gates": gates, "reward": 0.0, "trace_diff": None, "error_hash": None}
    staged = work / f"{block}.sv"
    shutil.copyfile(candidate, staged)
    gates["lint"] = _lint([staged], block, work)
    if gates["lint"]["status"] != "pass":
        result["reward"] = -10 + max(-5, -0.5 * gates["lint"]["error_count"])
        return result

    vectors, _, bins = REPLAYS[block]()
    bundle = capture(block, work) if bundle is None else bundle
    if bundle["block"] != block or bundle["vector_sha256"] != vector_id(vectors) or len(bundle["samples"]) != len(vectors):
        raise RuntimeError("Compiled reference and replay do not agree")
    grade = simulate(staged, work / "simulation", vectors, BLOCKS[block]["outputs"], bundle["samples"])
    count, matches = grade["compared"], grade["matched"]
    if count != len(vectors):
        raise RuntimeError("The scoreboard did not compare every cycle")
    result["reward"] = 100.0 * matches / count
    gates["simulation"] = {"status": "pass" if count == matches else "fail", "match_pct": round(result["reward"], 4),
                           "matching_cycles": matches, "total_cycles": count}
    if matches != count:
        result["trace_diff"], result["error_hash"] = slice_counterexample(grade["mismatches"])
        return result

    settings = {"minimum_line_pct": 90, "minimum_branch_pct": 75, "required_bins": BLOCKS[block]["functional_bins"],
                "qor_lut_budget": 256, "qor_ff_budget": 128}
    gates["coverage"] = _coverage(work / "simulation", [staged], set(bins), settings)
    if gates["coverage"]["status"] != "pass":
        return result
    result["reward"] += 20
    gates["formal"], result["trace_diff"], result["error_hash"] = formal(block, staged, bundle["model"], work / "formal")
    if gates["formal"]["status"] != "pass":
        return result
    result["reward"] += 30
    gates["synthesis"] = _synthesize([staged], block, work, "ice40", settings)
    if gates["synthesis"]["status"] == "pass":
        result["reward"] += gates["synthesis"]["qor_bonus"]
        result["status"] = "pass"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--block", choices=BLOCKS, required=True)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="resil-z80-") as tmp:
        work = Path(tmp)
        if args.capture:
            result = capture(args.block, work)
        else:
            candidate = args.candidate or TARGET / "rtl" / f"{args.block}.sv"
            bundle = json.loads(args.bundle.read_text(encoding="utf-8")) if args.bundle else None
            result = verify(args.block, candidate, work, bundle)
    payload = json.dumps(result, indent=None if args.capture else 2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return int(not args.capture and result["status"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
