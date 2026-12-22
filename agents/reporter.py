"""Render a one-page Markdown sign-off directly from deterministic gate results."""

import argparse
import hashlib
import json
from pathlib import Path


def render_signoff(result, candidate, *, cost_usd=None, legacy_cost_usd=None):
    gates = result["gates"]
    lint, sim, coverage, formal, synthesis = (gates[name] for name in
                                              ("lint", "simulation", "coverage", "formal", "synthesis"))
    model = result["reference"]
    boundaries = result["acceptance"]
    proof = formal.get("prove", {})
    cover = formal.get("cover", {})
    matched = f"{sim['matching_cycles']:,}/{sim['total_cycles']:,} cycles, {sim['match_pct']:g}%" if "match_pct" in sim else "No comparison"
    coverage_summary = (
        f"{coverage['line_pct']:g}% line, {coverage['branch_pct']:g}% branch, "
        f"{len(coverage['hit_bins'])} functional bins hit"
        if "line_pct" in coverage else "Coverage unavailable"
    )
    missing = coverage.get("uncovered_bins", [])
    if missing:
        coverage_summary += ". Uncovered: " + ", ".join(missing)
    formal_summary = "No formal result"
    if "status" in proof:
        proof_engine = f" ({proof['engine']})" if proof.get("engine") else ""
        cover_engine = f" ({cover['engine']})" if cover.get("engine") else ""
        formal_summary = f"Equivalence prove {proof['status']}{proof_engine}; cover {cover['status']}{cover_engine}"
    resources = (f"{synthesis['family']}, {synthesis['luts']} LUTs, {synthesis['ffs']} flip-flops"
                 if "luts" in synthesis else "Resource counts unavailable")
    match_status = "zero observed differences" if sim.get("match_pct") == 100.0 else boundaries["digital_match"]
    reward = result.get("reward")
    reward_display = f"{reward:.4f} / 170" if reward is not None else "Unavailable"
    digest = hashlib.sha256(candidate.replace(b"\r\n", b"\n")).hexdigest()
    lines = [
        f"# ReSil sign-off · {result['target']} / {result['subblock']}", "",
        f"**Digital verification verdict** `{result['status'].upper()}`  ",
        f"**Reference** {model['type'].replace('_', ' ')} {model['revision']}  ",
        f"**Candidate SHA-256** `{digest}`  ",
        f"**Deterministic score** {reward_display}", "",
        "| Gate | Verdict | Evidence |", "| --- | --- | --- |",
        f"| 1. Verilator lint | {lint['status']} | {lint.get('error_count', 'Unavailable')} diagnostics |",
        f"| 2. Scoreboard | {sim['status']} | {matched} |",
        f"| 3. Coverage | {coverage['status']} | {coverage_summary} |",
        f"| 4. SymbiYosys | {formal['status']} | {formal_summary} |",
        f"| 5. Yosys | {synthesis['status']} | {resources} |", "",
        f"**Waveform comparison** {match_status} on the recorded digital test vectors.  ",
        f"**FPGA mapping** `{boundaries['fpga_mapping']}` · **Timing closure** `{boundaries['fpga_timing_closure']}`  ",
        f"**Physical board and host qualification** `{boundaries['board_host_qualification']}`",
    ]
    if formal.get("assumption"):
        lines.extend(["", f"**Proof assumptions** {formal['assumption']}  ",
                      f"**Directed cover search** {len(cover.get('reached', []))}/{len(formal['cover_goals'])} goals reached "
                      f"within {formal['depth']} steps. Goals: {', '.join(formal['cover_goals'])}."])
    if result.get("trace_diff"):
        lines.extend(["", f"**Counterexample** See the compact diff in the verification JSON. Hash `{result['error_hash']}`."])
    if cost_usd is not None:
        lines.extend(["", f"**Run API cost** ${cost_usd:.5f}."])
    legacy = f"${legacy_cost_usd:.2f}" if legacy_cost_usd is not None else "Unavailable for this protocol-model benchmark"
    lines.extend(["", f"**Legacy part unit cost** {legacy}.", ""])
    return "\n".join(lines)


def write_signoff(output, result, candidate, **kwargs):
    Path(output).write_text(render_signoff(result, candidate, **kwargs), encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verification", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--api-cost-usd", type=float)
    parser.add_argument("--legacy-cost-usd", type=float)
    args = parser.parse_args()
    result = json.loads(args.verification.read_text(encoding="utf-8-sig"))
    write_signoff(args.out, result, args.candidate.read_bytes(),
                  cost_usd=args.api_cost_usd, legacy_cost_usd=args.legacy_cost_usd)


if __name__ == "__main__":
    main()
