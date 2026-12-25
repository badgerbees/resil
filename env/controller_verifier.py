"""Offline verification and artifact generation for the scoped integration model."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from env.cex_slicer import slice_counterexample, slice_formal_vcd
from env.legacy_env import verify
from env.verifier import TARGET, _coverage, _lint, _run, _simulate, _synthesize
from targets.mil_std_1553b.tests.controller_cases import INTERFACES, replay


RTL = TARGET / "rtl"
TESTS = TARGET / "tests"
TOP = "mil_std_1553b_top"
SETTINGS = {"minimum_line_pct": 85, "minimum_branch_pct": 75, "required_bins": [],
            "qor_lut_budget": 512, "qor_ff_budget": 256}


def _declarations(pins, direction):
    return [f"{direction} wire {f'[{width - 1}:0] ' if width > 1 else ''}{pin}" for pin, width in pins.items()]


def _simulation_subject(source, module, work, inputs, outputs):
    if "clk" in inputs:
        return [source], module
    shim = work / "replay_top.sv"
    ports = ["input wire clk", *_declarations(inputs, "input"), *_declarations(outputs, "output")]
    wiring = ", ".join(f".{pin}({pin})" for pin in (*inputs, *outputs))
    shim.write_text(f"module replay_top({', '.join(ports)}); {module} subject({wiring}); endmodule\n", encoding="utf-8")
    return [source, shim], shim.stem


def _formal_block(work, block, golden, inputs, outputs):
    ports = ", ".join(_declarations({"clk": 1, **inputs}, "input"))
    wire_lines = []
    for side in ("dut", "ref"):
        for pin, width in outputs.items():
            wire_lines.extend(_declarations({f"{side}_{pin}": width}, ""))
    join_inputs = ", ".join(f".{pin}({pin})" for pin in inputs)
    assertions = "\n".join(f"            assert(dut_{pin} == ref_{pin});" for pin in outputs)
    cover = {
        "word_framer_parity": "dut_rx_sync_ok && dut_rx_parity_ok",
        "csr_regfile": "dut_addressed && dut_supported && dut_start",
        "bc_rt_fsm": "dut_tx_request && dut_tx_data_kind",
    }[block]
    proof_ports = {"proof_state": 4, "proof_age": 11} if block == "bc_rt_fsm" else {}
    for side in ("dut", "ref"):
        wire_lines.extend(_declarations({f"{side}_{pin}": width for pin, width in proof_ports.items()}, ""))
    if proof_ports:
        assertions += "\n            assert(dut_proof_state == ref_proof_state);\n" \
                      "            if (dut_proof_state >= 5 && dut_proof_state <= 8) assert(dut_proof_age == ref_proof_age);"
    inst = [f"{module} {side}_instance({join_inputs}, " +
            ", ".join(f".{pin}({side}_{pin})" for pin in (*outputs, *proof_ports)) + ");"
            for side, module in (("dut", block), ("ref", golden))]
    reset = "if (!started) assume (!rst_n);" if "rst_n" in inputs else ""
    (work / "miter.sv").write_text(f"""module block_miter({ports});
    {'; '.join(wire_lines)};
    {chr(10).join(inst)}
    reg started = 0;
    always @(posedge clk) begin
        started <= 1;
        {reset}
        if (started) begin
{assertions}
            cover ({cover});
        end
    end
endmodule
""", encoding="utf-8")
    scope = "sequential pin equivalence" if "clk" in inputs else "combinational pin equivalence"
    result = _formal(work, "block_miter", [f"{block}.sv", f"{golden}.sv", "miter.sv"], scope)
    if result["prove"] == "fail":
        for witness in sorted(work.glob("proof_prove/engine_*/trace.vcd")):
            result["trace_diff"], result["error_hash"] = slice_formal_vcd(
                witness, miter="block_miter", inputs=tuple(pin for pin in inputs if pin != "clk"), outputs=tuple(outputs),
                expected_prefix="ref", observed_prefix="dut")
            if result["trace_diff"]:
                break
    return result


def _formal(work, top, filenames, scope):
    (work / "proof.sby").write_text(f"""[tasks]
prove
cover
[options]
prove: mode prove
prove: depth 8
cover: mode cover
cover: depth 20
prove: vcd_sim on
timeout 115
[engines]
prove: smtbmc --unroll z3
prove: abc pdr
cover: smtbmc --unroll z3
[script]
read_verilog -formal -sv {' '.join(filenames)}
prep -top {top} -flatten
[files]
{chr(10).join(filenames)}
""", encoding="utf-8")
    _run(["sby", "proof.sby"], work)
    results = {}
    for task in ("prove", "cover"):
        path = work / f"proof_{task}" / "status"
        results[task] = path.read_text(encoding="utf-8").split()[0].lower() if path.is_file() else "error"
    return {"status": "pass" if set(results.values()) == {"pass"} else "fail", "scope": scope, **results}


def _stage(files, work):
    result = []
    for source in files:
        destination = work / source.name
        shutil.copyfile(source, destination)
        result.append(destination)
    return result


def verify_block(block):
    inputs, outputs = INTERFACES[block]
    vectors, bins = replay(block)
    golden = f"{block}_oracle"
    gates = {name: {"status": "skipped"} for name in ("lint", "simulation", "coverage", "formal", "synthesis")}
    with TemporaryDirectory(prefix="resil-block-") as tmp:
        work = Path(tmp)
        candidate, reference = _stage([RTL / f"{block}.sv", TARGET / "oracle" / block / f"{golden}.sv"], work)
        gates["lint"] = _lint([candidate], block, work)
        if gates["lint"]["status"] != "pass":
            return gates
        vectors_args = {"vectors": vectors, "outputs": list(outputs)}
        reference_files, reference_top = _simulation_subject(reference, golden, work, inputs, outputs)
        observed = _simulate(reference_files, reference_top, work / "golden", vectors_args)["observed"]
        candidate_files, candidate_top = _simulation_subject(candidate, block, work, inputs, outputs)
        result = _simulate(candidate_files, candidate_top, work / "simulation", {**vectors_args, "reference": observed}, coverage=True)
        matched = result["matched"]
        passed = matched == len(vectors) == result["compared"]
        gates["simulation"] = {"status": "pass" if passed else "fail", "matching_cycles": matched,
                               "total_cycles": len(vectors), "match_pct": round(100 * matched / len(vectors), 4)}
        if not passed:
            gates["simulation"]["trace_diff"], gates["simulation"]["error_hash"] = slice_counterexample(result["mismatches"])
            return gates

        settings = SETTINGS | {"required_bins": bins}
        gates["coverage"] = _coverage(work / "simulation", [candidate], set(bins), settings)
        # Reduction-only/combinational logic may compile to no branch points.
        coverage = gates["coverage"]
        if block == "word_framer_parity" and coverage.get("branch_points") == 0 and coverage.get("line_pct", 0) >= 85:
            coverage.update(status="pass", branch_pct=None)
        if coverage["status"] != "pass":
            return gates
        gates["formal"] = _formal_block(work, block, golden, inputs, outputs)
        if gates["formal"]["status"] != "pass":
            return gates
        gates["synthesis"] = _synthesize([candidate], block, work, "ice40", settings)
        return gates


def verify_controller(output):
    from cocotb_tools.check_results import get_results
    from cocotb_tools.runner import get_runner

    gates = {name: {"status": "skipped"} for name in ("lint", "simulation", "coverage", "formal", "synthesis")}
    with TemporaryDirectory(prefix="resil-controller-") as tmp:
        work = Path(tmp)
        sources = _stage(sorted(RTL.glob("*.sv")), work)
        gates["lint"] = _lint(sources, TOP, work)
        if gates["lint"]["status"] != "pass":
            return gates
        link, = _stage([TESTS / "mil_std_1553b_link.sv"], work)
        sim = work / "simulation"
        sim.mkdir()
        pin_file = sim / "link.json"
        runner = get_runner("verilator")
        runner.build(sources=[*sources, link], hdl_toplevel=link.stem, build_dir=sim / "build",
                     timescale=("1ns", "1ps"), build_args=["--coverage"], log_file=sim / "build.log")
        results = runner.test(hdl_toplevel=link.stem, test_module="targets.mil_std_1553b.tests.link_bench", test_dir=sim,
                              extra_env={"RESIL_LINK_RESULT": str(pin_file)}, log_file=sim / "test.log")
        if get_results(results) != (1, 0) or not pin_file.is_file():
            gates["simulation"] = {"status": "fail", "diagnostics": (sim / "test.log").read_text().splitlines()[-17:]}
            return gates
        replay_data = json.loads(pin_file.read_text(encoding="utf-8"))
        if output:
            (output / "pin-traces.json").write_text(json.dumps(replay_data, indent=2), encoding="utf-8")
        gates["simulation"] = {"status": "pass", "scenarios": list(replay_data),
                               "response_cycles": replay_data["valid_transfer"]["response_cycles"],
                               "timeout_cycles": replay_data["missing_rt"]["timeout_cycles"]}
        gates["coverage"] = _coverage(sim, sources, set(replay_data), SETTINGS | {"required_bins": list(replay_data)})
        if gates["coverage"]["status"] != "pass":
            return gates
        # Integrated formal proves specific safety properties; the independent
        # block jobs prove pin-level equivalence against their reference models.
        properties, = _stage([TESTS / "top_properties.sv"], work)
        gates["formal"] = _formal(work, properties.stem, [source.name for source in [*sources, properties]],
                                  "integrated reset, transmit markers, output gating, and event exclusivity")
        if gates["formal"]["status"] != "pass":
            return gates
        gates["synthesis"] = _synthesize(sources, TOP, work, "ice40", SETTINGS)
        if output and gates["synthesis"]["status"] == "pass":
            shutil.copyfile(work / "mapped.json", output / "controller-netlist.json")
        return gates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--block", required=True, choices=("manchester_codec", *INTERFACES, TOP))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.block == "manchester_codec":
        gates = verify(RTL / "manchester_codec.sv", extra_fixtures=[TARGET / "spec/manchester_codec/fixtures/reset_recovery.json"])["gates"]
    elif args.block == TOP:
        gates = verify_controller(args.output.parent if args.output else None)
    else:
        gates = verify_block(args.block)
    rendered = json.dumps(gates, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return int(any(gate["status"] != "pass" for gate in gates.values()))


if __name__ == "__main__":
    raise SystemExit(main())
