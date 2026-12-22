"""ARINC target adapter for the existing ReSil gate tools and score policy."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from env.cex_slicer import slice_counterexample
from env.verifier import _coverage, _lint, _run, _synthesize
from targets.arinc_429.tests.vectors import replay


TARGET = Path(__file__).resolve().parent
CONTRACT = json.loads((TARGET / "spec" / "ports.json").read_text(encoding="utf-8"))
BLOCKS = CONTRACT["blocks"]
GATE_NAMES = ("lint", "simulation", "coverage", "formal", "synthesis")
DEPTH = 365


def simulate(source, work, vectors, outputs, reference=None):
    from cocotb_tools.check_results import get_results
    from cocotb_tools.runner import get_runner

    work.mkdir()
    stimulus = {"vectors": vectors, "outputs": list(outputs), "reference": reference}
    (work / "vectors.json").write_text(json.dumps(stimulus), encoding="utf-8")
    runner = get_runner("verilator")
    runner.build(sources=[source], hdl_toplevel=source.stem, build_dir=work / "build",
                 timescale=("1ns", "1ps"), build_args=["--coverage"] if reference is not None else [],
                 log_file=work / "build.log")
    result = runner.test(hdl_toplevel=source.stem, test_module="targets.arinc_429.tests.bench", test_dir=work,
                         seed=429, extra_env={"RESIL_SIM_INPUT": str(work / "vectors.json"),
                                             "RESIL_SIM_RESULT": str(work / "result.json")}, log_file=work / "test.log")
    if get_results(result) != (1, 0) or not (work / "result.json").is_file():
        raise RuntimeError("The target pyUVM replay did not complete")
    return json.loads((work / "result.json").read_text(encoding="utf-8"))


def vector_id(vectors):
    return hashlib.sha256(json.dumps(vectors, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def capture(block, work):
    reference = TARGET / "oracle" / block / f"{block}_oracle.sv"
    vectors, checks, _ = replay(block)
    samples = simulate(reference, work / "probe", vectors, BLOCKS[block]["outputs"])["observed"]
    if len(samples) != len(vectors):
        raise RuntimeError("Oracle did not sample every cycle")
    for cycle, expected in checks.items():
        if any(samples[cycle][pin] != value for pin, value in expected.items()):
            raise RuntimeError(f"Oracle disagrees with the public expectations at cycle {cycle}")
    # A grading job needs compiled logic for equivalence. Oracle RTL remains
    # mounted only in the trusted capture job, outside both model and grading.
    staged = work / "oracle.sv"
    shutil.copyfile(reference, staged)
    complete = _run(["yosys", "-Q", "-T", "-q", "-p",
                     f"read_verilog -sv oracle.sv; hierarchy -check -top {reference.stem}; proc; opt; write_rtlil reference.il"], work)
    if complete.returncode:
        raise RuntimeError("Compiled reference export failed")
    return {"block": block, "vector_sha256": vector_id(vectors), "samples": samples,
            "model": (work / "reference.il").read_text(encoding="utf-8")}


def _pins(ports, direction):
    return [f"{direction} wire {f'[{width - 1}:0] ' if width > 1 else ''}{pin}" for pin, width in ports.items()]


def _miter(block, use_witness):
    spec = BLOCKS[block]
    inputs, outputs = spec["inputs"], spec["outputs"]
    declarations = ", ".join(_pins(inputs, "input"))
    wiring = ", ".join(f".{pin}" for pin in inputs)
    proof_pins = {"witness_progress": 16 if block.endswith("_tx") else 17, "witness_word": 32}
    registered = (outputs | proof_pins) if use_witness else outputs
    define = []
    for side in ("expected", "observed"):
        define += _pins({f"{side}_{pin}": width for pin, width in registered.items()}, "")
    # Reference witness ports exist even when the life-cycle candidate does not
    # expose any internal state. Leave them open in the public-pins-only proof.
    expected = ", ".join(f".{pin}(expected_{pin})" for pin in registered)
    observed = ", ".join(f".{pin}(observed_{pin})" for pin in registered)
    assertions = "\n".join(f"            assert (expected_{pin} == observed_{pin});" for pin in registered)
    if block.endswith("_tx"):
        cover = """
        assume (word_valid);
        hi_pulse: cover (observed_tx_hi);
        lo_pulse: cover (observed_tx_lo);
        gap_finished: cover (edge_count >= 360 && observed_word_ready);
        """
    else:
        cover = """
        if (case_id == 2) assume ({rx_hi, rx_lo} == (edge_count == 1 ? 2'b11 : 2'b00));
        else if (edge_count == 0 || edge_count > 320 || slot >= 5) assume ({rx_hi, rx_lo} == 2'b00);
        else assume ({rx_hi, rx_lo} == ((edge_count >= 311 && case_id == 0) ? 2'b10 : 2'b01));
        valid_word: cover (observed_word_valid);
        parity_error: cover (observed_parity_err);
        invalid_state: cover (observed_line_err);
        """
    extra = "(* anyconst *) reg [1:0] case_id; reg [3:0] slot = 0;" if block.endswith("_parity") else ""
    advance = "if (edge_count != 0) slot <= slot == 9 ? 4'd0 : slot + 1'b1;" if extra else ""
    return f"""module arinc_miter({declarations});
    {'; '.join(define)};
    {block}_oracle model({wiring}, {expected});
    {block} candidate({wiring}, {observed});
    reg started = 0;
`ifdef ARINC_COVER
    reg [8:0] edge_count = 0;
    {extra}
    always @(posedge clk) begin
        edge_count <= edge_count + 1'b1;
        {advance}
        assume (rst_n == (edge_count != 0));
        {cover}
    end
`endif
    always @(posedge clk) begin
        started <= 1;
        if (!started) assume (!rst_n);
        if (started) begin
{assertions}
        end
    end
endmodule
"""


def _formal_diff(path, block):
    """Reduce a Yosys witness to public rising-edge samples only."""
    inputs = [pin for pin in BLOCKS[block]["inputs"] if pin != "clk"]
    outputs = list(BLOCKS[block]["outputs"])
    names = {"clk", *inputs, *(f"{side}_{pin}" for side in ("expected", "observed") for pin in outputs)}
    symbols, scopes, sample, snapshots = {}, [], {}, []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            fields = line.split()
            if not fields:
                continue
            token = fields[0]
            if token == "$scope":
                scopes.append(fields[2])
            elif token == "$upscope":
                scopes.pop()
            elif token == "$var" and scopes == ["arinc_miter"] and fields[4] in names:
                symbols.setdefault(fields[3], []).append(fields[4])
            elif token == "$enddefinitions":
                break
        for line in stream:
            fields = line.split()
            if not fields:
                continue
            token = fields[0]
            if token.startswith("#") and "clk" in sample:
                snapshots.append(dict(sample))
            elif token[0] in "01" and token[1:] in symbols:
                for name in symbols[token[1:]]:
                    sample[name] = int(token[0])
            elif token[0] == "b" and len(fields) == 2 and set(token[1:]) <= {"0", "1"}:
                for name in symbols.get(fields[1], ()):
                    sample[name] = int(token[1:], 2)
        if "clk" in sample:
            snapshots.append(sample)
    edges = [(low, high) for low, high in zip(snapshots, snapshots[1:]) if not low["clk"] and high["clk"]]
    mismatches = []
    for cycle, (low, high) in enumerate(edges):
        if not names <= high.keys() or not set(inputs) <= low.keys():
            continue
        different = [pin for pin in outputs if high[f"expected_{pin}"] != high[f"observed_{pin}"]]
        if different:
            mismatches.append({"cycle": cycle, "inputs": {pin: low[pin] for pin in inputs},
                               "expected": {pin: high[f"expected_{pin}"] for pin in different},
                               "observed": {pin: high[f"observed_{pin}"] for pin in different}})
    return slice_counterexample(mismatches)


def formal(block, candidate, model, work, use_witness):
    work.mkdir()
    shutil.copyfile(candidate, work / candidate.name)
    (work / "reference.il").write_text(model, encoding="utf-8")
    (work / "miter.sv").write_text(_miter(block, use_witness), encoding="utf-8")
    (work / "target.sby").write_text(f"""[tasks]
prove
cover
[options]
prove: mode prove
prove: depth 8
prove: vcd_sim on
cover: mode cover
cover: depth {DEPTH}
timeout 95
[engines]
prove: smtbmc --unroll z3
prove: abc pdr
cover: smtbmc --unroll z3
[script]
read_rtlil reference.il
prove: read_verilog -formal -sv {candidate.name} miter.sv
cover: read_verilog -formal -sv -D ARINC_COVER {candidate.name} miter.sv
prep -top arinc_miter -flatten
[files]
reference.il
{candidate.name}
miter.sv
""", encoding="utf-8")
    completed = _run(["sby", "target.sby"], work)
    result = {"status": "fail", "scope": "Sequential port equivalence after one synchronous reset", "cover_depth": DEPTH}
    for task in ("prove", "cover"):
        root = work / f"target_{task}"
        status = root / "status"
        log = root / "logfile.txt"
        result[task] = {"status": status.read_text().split()[0].lower() if status.is_file() else "error"}
        if log.is_file():
            lines = log.read_text(encoding="utf-8", errors="replace")
            engine = re.search(r"summary: engine_\d+ \(([^)]+)\) returned pass", lines, re.IGNORECASE)
            if engine:
                result[task]["engine"] = engine[1]
            if task == "cover":
                reached = sorted(set(re.findall(r"reached cover statement arinc_miter\.(\w+)", lines)))
                result[task]["reached"] = reached
                if len(reached) != 3 and result[task]["status"] == "pass":
                    result[task]["status"] = "error"
    if completed.returncode == 0 and all(result[task]["status"] == "pass" for task in ("prove", "cover")):
        result["status"] = "pass"
    diff = signature = None
    if result["prove"]["status"] == "fail":
        for path in sorted((work / "target_prove").glob("engine_*/trace.vcd")):
            diff, signature = _formal_diff(path, block)
            if diff:
                break
    return result, diff, signature


def verify(block, candidate, work, bundle=None, use_witness=False):
    gates = {name: {"status": "skipped"} for name in GATE_NAMES}
    result = {"target": CONTRACT["target"], "block": block, "reference": CONTRACT["reference"],
              "status": "fail", "gates": gates, "reward": 0.0, "trace_diff": None, "error_hash": None}
    staged = work / f"{block}.sv"
    shutil.copyfile(candidate, staged)
    gates["lint"] = _lint([staged], block, work)
    if gates["lint"]["status"] != "pass":
        result["reward"] = -10 + max(-5, -0.5 * gates["lint"]["error_count"])
        return result
    vectors, _, bins = replay(block)
    bundle = capture(block, work) if bundle is None else bundle
    if bundle["block"] != block or bundle["vector_sha256"] != vector_id(vectors) or len(bundle["samples"]) != len(vectors):
        raise ValueError("Captured reference does not match this replay")
    grade = simulate(staged, work / "simulation", vectors, BLOCKS[block]["outputs"], bundle["samples"])
    count, matched = grade["compared"], grade["matched"]
    if count != len(vectors):
        raise RuntimeError("The scoreboard did not compare every cycle")
    result["reward"] = 100.0 * matched / count
    gates["simulation"] = {"status": "pass" if count == matched else "fail", "match_pct": round(result["reward"], 4),
                           "matching_cycles": matched, "total_cycles": count}
    if matched != count:
        result["trace_diff"], result["error_hash"] = slice_counterexample(grade["mismatches"])
        return result
    settings = {"minimum_line_pct": 90, "minimum_branch_pct": 75, "required_bins": BLOCKS[block]["functional_bins"],
                "qor_lut_budget": 256, "qor_ff_budget": 128}
    gates["coverage"] = _coverage(work / "simulation", [staged], set(bins), settings)
    if gates["coverage"]["status"] != "pass":
        return result
    result["reward"] += 20
    gates["formal"], result["trace_diff"], result["error_hash"] = formal(block, staged, bundle["model"], work / "formal", use_witness)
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
    with TemporaryDirectory(prefix="resil-arinc-") as tmp:
        work = Path(tmp)
        if args.capture:
            result = capture(args.block, work)
        else:
            candidate = args.candidate or TARGET / "rtl" / f"{args.block}.sv"
            result = verify(args.block, candidate, work,
                            json.loads(args.bundle.read_text(encoding="utf-8")) if args.bundle else None,
                            use_witness=args.candidate is None)
    payload = json.dumps(result, indent=None if args.capture else 2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return int(not args.capture and result["status"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
