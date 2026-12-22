"""Trusted, offline Manchester codec verifier. Only structured results leave this boundary."""

import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from env.cex_slicer import slice_counterexample
from env.formal import compile_reference, run_formal
from targets.mil_std_1553b.tests.manchester_codec.vectors import directed_scenarios


TARGET = Path(__file__).resolve().parents[1] / "targets" / "mil_std_1553b"
SPEC = TARGET / "spec" / "manchester_codec"
ORACLE = TARGET / "oracle" / "manchester_codec" / "manchester_codec_oracle.sv"
BENCH = "targets.mil_std_1553b.tests.manchester_codec.codec_bench"
FORMAL_ASSETS = TARGET / "tests" / "manchester_codec" / "formal"
INPUTS = ("rst_n", "rx_manch", "tx_bit", "tx_valid")
OUTPUTS = ("rx_bit", "rx_valid", "tx_manch")
FAMILIES = {
    "ice40": ("synth_ice40", r"SB_LUT4", r"SB_DFF.*"),
    "ecp5": ("synth_ecp5", r"LUT4", r"TRELLIS_FF"),
    "gowin": ("synth_gowin", r"LUT[1-4]", r"DFF.*"),
}
DEFAULT_FIXTURE = SPEC / "fixtures" / "pass_case.json"
TOOL_TIMEOUT = 120


def load_fixture(path):
    """Drive every rising edge, starting at cycle zero.

    At an explicit entry, rx_manch defaults to zero (idle) when omitted.
    Other omitted inputs retain their previous values. Between entries, all
    inputs hold their last driven values and the clock continues to advance.
    Expectations describe sampled outputs at explicit entries only.
    """
    path = Path(path)
    fixture = json.loads(path.read_text(encoding="utf-8"))
    contract = {
        "block": "manchester_codec", "spec_version": "v1.0", "clock_mhz": 48,
        "half_bit_cycles": 24, "full_bit_cycles": 48,
        "reset": "rst_n_active_low_sync", "sampling_edge": "posedge",
    }
    if any(fixture.get(key) != value for key, value in contract.items()):
        raise ValueError(f"Fixture does not match the codec v1.0 timing contract: {path.name}")
    rows = fixture["cycles"]
    if not rows or rows[0]["cycle"] != 0:
        raise ValueError("Fixture must start at cycle 0")

    inputs = dict.fromkeys(INPUTS, 0)
    vectors = []
    checks = {}
    for row in rows:
        cycle = row["cycle"]
        if type(cycle) is not int or cycle < len(vectors):
            raise ValueError("Fixture cycles must be strictly increasing integers")
        vectors.extend([inputs] * (cycle - len(vectors)))
        inputs = {**inputs, "rx_manch": 0}
        expected = {}
        for pin, value in row.items():
            if pin == "cycle":
                continue
            if type(value) is not int or value not in (0, 1):
                raise ValueError(f"Cycle {cycle}: {pin} must be 0 or 1")
            if pin in INPUTS:
                inputs[pin] = value
            elif pin.startswith("expected_") and pin.removeprefix("expected_") in OUTPUTS:
                expected[pin.removeprefix("expected_")] = value
            else:
                raise ValueError(f"Cycle {cycle}: unknown fixture field {pin}")
        vectors.append(inputs)
        if expected:
            checks[cycle] = expected
    return vectors, checks


def _stimulus(extra_fixtures):
    vectors, checks = load_fixture(DEFAULT_FIXTURE)
    bins = {"reset_idle", "tx_one"}
    for name, case, expected in directed_scenarios():
        checks.update({len(vectors) + cycle: outputs for cycle, outputs in expected.items()})
        vectors.extend(case)
        bins.add(name)
    for path in extra_fixtures:
        case, expected = load_fixture(path)
        checks.update({len(vectors) + cycle: outputs for cycle, outputs in expected.items()})
        vectors.extend(case)
    return vectors, checks, bins


def capture_reference(extra_fixtures=()):
    """Trusted probe entry point. Export only the ordered sampled outputs of the reference."""
    vectors, checks, _ = _stimulus(extra_fixtures)
    with TemporaryDirectory(prefix="resil-probe-") as tmp:
        try:
            observed = _simulate([ORACLE], ORACLE.stem, Path(tmp) / "reference", {"vectors": vectors})["observed"]
        except (Exception, SystemExit):
            raise ValueError("Private reference simulation failed.") from None
    _validate_reference(observed, vectors, checks)
    return observed


def _validate_reference(reference, vectors, checks):
    if not isinstance(reference, list) or len(reference) != len(vectors) or any(
        not isinstance(sample, dict) or set(sample) != set(OUTPUTS)
        or any(type(value) is not int or value not in (0, 1) for value in sample.values())
        for sample in reference
    ):
        raise ValueError("Reference trace does not match the public cycle and pin contract.")
    if any(reference[cycle][pin] != value for cycle, expected in checks.items() for pin, value in expected.items()):
        raise ValueError("Reference disagrees with a public fixture expectation.")


def _run(args, work):
    return subprocess.run(args, cwd=work, capture_output=True, text=True, timeout=TOOL_TIMEOUT, check=False)


def _lint(sources, top, work):
    completed = _run(["verilator", "--lint-only", "-Wall", "--top-module", top, *sources], work)
    if completed.returncode == 0:
        return {"status": "pass", "error_count": 0, "diagnostics": []}
    diagnostics = [line for line in completed.stderr.splitlines() if line.startswith(("%Warning", "%Error"))]
    diagnostics = [line for line in diagnostics if not line.startswith("%Error: Exiting due to")]
    return {
        "status": "fail", "error_count": max(1, len(diagnostics)),
        "diagnostics": diagnostics[:20] or ["Verilator lint did not complete."],
    }


def _simulate(sources, top, work, stimulus, *, coverage=False):
    from cocotb_tools.check_results import get_results
    from cocotb_tools.runner import get_runner

    work.mkdir()
    input_path = work / "stimulus.json"
    output_path = work / "result.json"
    input_path.write_text(json.dumps(stimulus), encoding="utf-8")
    runner = get_runner("verilator")
    runner.build(
        sources=sources, hdl_toplevel=top, build_dir=work / "build",
        timescale=("1ns", "1ps"), build_args=["--coverage"] if coverage else [],
        log_file=work / "build.log",
    )
    results = runner.test(
        hdl_toplevel=top, test_module=BENCH, test_dir=work, seed=1553,
        extra_env={"RESIL_SIM_INPUT": str(input_path), "RESIL_SIM_RESULT": str(output_path)},
        log_file=work / "test.log",
    )
    if get_results(results) != (1, 0) or not output_path.is_file():
        raise RuntimeError("The pyuvm replay did not complete")
    return json.loads(output_path.read_text(encoding="utf-8"))


def _coverage(work, sources, bins, settings):
    info = work / "coverage.info"
    completed = _run(["verilator_coverage", "--write-info", str(info), "coverage.dat"], work)
    if completed.returncode != 0 or not info.is_file():
        return {"status": "fail", "diagnostics": ["Verilator coverage export failed."]}

    line_hits = []
    branch_hits = []
    source_paths = {source.resolve() for source in sources}
    candidate_record = False
    for line in info.read_text(encoding="utf-8").splitlines():
        if line.startswith("SF:"):
            candidate_record = (work / line[3:]).resolve() in source_paths
        elif line == "end_of_record":
            candidate_record = False
        elif candidate_record and line.startswith("DA:"):
            line_hits.append(int(line.split(",")[1]) > 0)
        elif candidate_record and line.startswith("BRDA:"):
            hits = line.rsplit(",", 1)[1]
            branch_hits.append(hits != "-" and int(hits) > 0)

    line_pct = 100 * sum(line_hits) / len(line_hits) if line_hits else 0.0
    branch_pct = 100 * sum(branch_hits) / len(branch_hits) if branch_hits else 0.0
    missing = sorted(set(settings["required_bins"]) - bins)
    passed = bool(line_hits and branch_hits and not missing
                  and line_pct >= settings["minimum_line_pct"]
                  and branch_pct >= settings["minimum_branch_pct"])
    return {
        "status": "pass" if passed else "fail", "line_pct": round(line_pct, 4),
        "branch_pct": round(branch_pct, 4), "line_points": len(line_hits),
        "branch_points": len(branch_hits), "hit_bins": sorted(bins), "uncovered_bins": missing,
    }


def _synthesize(sources, top, work, family, settings):
    command, lut_type, ff_type = FAMILIES[family]
    netlist = work / "mapped.json"
    filenames = " ".join(path.name for path in sources)
    script = (
        f"read_verilog -sv {filenames}; "
        f"hierarchy -check -top {top}; proc; "
        "select -assert-none t:$dlatch t:$adlatch t:$dlatchsr; "
        f"{command} -top {top} -json {netlist.name}; check -assert; stat"
    )
    completed = _run(["yosys", "-Q", "-T", "-q", "-p", script], work)
    if completed.returncode or not netlist.is_file():
        return {"status": "fail", "family": family, "diagnostics": completed.stderr.splitlines()[-15:]}
    cells = json.loads(netlist.read_text(encoding="utf-8"))["modules"][top]["cells"]
    counts = Counter(cell["type"] for cell in cells.values())
    luts = sum(count for cell, count in counts.items() if re.fullmatch(lut_type, cell))
    ffs = sum(count for cell, count in counts.items() if re.fullmatch(ff_type, cell))
    cost = (luts / settings["qor_lut_budget"] + ffs / settings["qor_ff_budget"]) / 2
    return {"status": "pass", "family": family, "luts": luts, "ffs": ffs,
            "qor_bonus": round(20 * max(0, 1 - cost), 4)}


def verify(candidate, *, sources=(), extra_fixtures=(), family="ice40", reference=None, formal_model=None):
    """Verify one codec candidate in the trusted tool container."""
    paths = [Path(path).resolve(strict=True) for path in (candidate, *sources)]
    if any("oracle" in path.parts or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.sv", path.name) for path in paths):
        raise ValueError("Candidate and support sources must be public SystemVerilog files with identifier filenames")
    if len({path.name for path in paths}) != len(paths):
        raise ValueError("Candidate and support source filenames must be distinct")
    if family not in FAMILIES:
        raise ValueError(f"Unsupported FPGA family: {family}")
    top = paths[0].stem
    gates = {name: {"status": "skipped"} for name in ("lint", "simulation", "coverage", "formal", "synthesis")}
    result = {
        "status": "fail", "target": "mil_std_1553b", "subblock": "manchester_codec",
        "reference": {"type": "protocol_model", "revision": "v1.0"}, "gates": gates,
        "reward": 0.0, "trace_diff": None, "error_hash": None,
        "acceptance": {"digital_match": "not_run", "fpga_mapping": "not_run",
                       "fpga_timing_closure": "not_run", "board_host_qualification": "not_run"},
    }

    with TemporaryDirectory(prefix="resil-verifier-") as tmp:
        work = Path(tmp)
        candidate_work = work / "candidate"
        candidate_work.mkdir()
        staged = [candidate_work / path.name for path in paths]
        for path, destination in zip(paths, staged):
            shutil.copyfile(path, destination)
        settings = json.loads((SPEC / "coverage.yml").read_text(encoding="utf-8"))

        gates["lint"] = _lint(staged, top, candidate_work)
        if gates["lint"]["status"] == "fail":
            result["reward"] = -10 + max(-5, -0.5 * gates["lint"]["error_count"])
            return result

        vectors, checks, bins = _stimulus(extra_fixtures)
        try:
            if reference is None:
                reference = capture_reference(extra_fixtures)
            else:
                _validate_reference(reference, vectors, checks)
        except ValueError as error:
            gates["simulation"] = {"status": "error", "diagnostics": [str(error)]}
            return result

        simulation_work = candidate_work / "simulation"
        try:
            scoreboard = _simulate(staged, top, simulation_work, {"vectors": vectors, "reference": reference}, coverage=True)
        except (Exception, SystemExit):
            gates["simulation"] = {"status": "error", "diagnostics": ["Candidate simulation did not complete."]}
            return result
        if scoreboard["compared"] != len(vectors):
            gates["simulation"] = {"status": "error", "diagnostics": ["Scoreboard did not compare every driven cycle."]}
            return result

        matched = scoreboard["matched"]
        score = 100 * matched / len(vectors)
        passed = matched == len(vectors)
        gates["simulation"] = {"status": "pass" if passed else "fail", "match_pct": round(score, 4),
                               "matching_cycles": matched, "total_cycles": len(vectors)}
        result["reward"] = score
        result["acceptance"]["digital_match"] = gates["simulation"]["status"]
        if not passed:
            result["trace_diff"], result["error_hash"] = slice_counterexample(scoreboard["mismatches"])
            return result

        gates["coverage"] = _coverage(simulation_work, staged, bins, settings)
        if gates["coverage"]["status"] == "fail":
            return result
        result["reward"] += 20.0

        try:
            if formal_model is None:
                formal_model = compile_reference(ORACLE)
            gates["formal"], diff, signature = run_formal(staged, top, work / "formal", FORMAL_ASSETS, formal_model)
        except (OSError, ValueError) as error:
            gates["formal"] = {"status": "error", "diagnostics": [str(error)]}
            return result
        if gates["formal"]["status"] != "pass":
            result.update(trace_diff=diff, error_hash=signature)
            return result
        result["reward"] += 30.0

        gates["synthesis"] = _synthesize(staged, top, candidate_work, family, settings)
        result["acceptance"]["fpga_mapping"] = gates["synthesis"]["status"]
        if gates["synthesis"]["status"] == "pass":
            result["reward"] += gates["synthesis"]["qor_bonus"]
            result["status"] = "pass"
        return result
