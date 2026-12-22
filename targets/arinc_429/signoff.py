"""Render the ARINC and preserved MIL controller evidence side by side."""

import argparse
import json
from pathlib import Path

from targets.arinc_429.bench import BLOCKS, GATE_NAMES


MIL_BLOCKS = ("manchester_codec", "word_framer_parity", "csr_regfile", "bc_rt_fsm", "mil_std_1553b_top")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def summarize(path, label):
    data = read(path)
    gates = data.get("gates", data)
    count = sum(gates.get(gate, {}).get("status") == "pass" for gate in GATE_NAMES)
    synthesis = gates.get("synthesis", {})
    area = (f"{synthesis['luts']} LUT / {synthesis['ffs']} FF"
            if synthesis.get("status") == "pass" else "Unavailable")
    return f"{label} · **{count}/5** · {area}", count


def render(mil, arinc, codec_run=None, live_run=None):
    left = [summarize(mil / f"{name}.json", name) for name in MIL_BLOCKS]
    right = [summarize(arinc / f"{name}.json", name) for name in BLOCKS]
    success = all(count == 5 for _, count in [*left, *right])
    lines = ["# ReSil target generalization sign-off", "",
             f"**Deterministic benchmark verdict** {'PASS' if success else 'INCOMPLETE'}", "",
             "| MIL-STD-1553B · prior controller demo | ARINC 429 · new target |",
             "| --- | --- |"]
    for index, (mil_row, _) in enumerate(left):
        arinc_row = right[index][0] if index < len(right) else "—"
        lines.append(f"| {mil_row} | {arinc_row} |")
    mil_cost = f"${read(codec_run)['cost_usd']:.5f} for the original codec trial" if codec_run else "Unavailable"
    lines.extend([f"| {mil_cost} | $0.00 for the offline baseline suite |", "",
                  "The five gates are Verilator lint, cocotb/pyUVM scoreboard, coverage, SymbiYosys prove/cover, and Yosys iCE40 synthesis. ARINC TX and RX resource counts are for separate netlists. The MIL counts come from the preserved controller demo at `b70910d`, including its integrated single-word top.", ""])
    for block in BLOCKS:
        gates = read(arinc / f"{block}.json")["gates"]
        simulation, coverage, proof = (gates[gate] for gate in ("simulation", "coverage", "formal"))
        if proof["status"] == "pass":
            matches = f"{simulation['matching_cycles']:,}/{simulation['total_cycles']:,} cycles match"
            cover = f"{len(proof['cover']['reached'])} formal cover goals reached"
            lines.append(f"- `{block}` · {matches} · {coverage['branch_pct']:.2f}% branch coverage · {cover}")
    lines.append("")
    if live_run:
        live = read(live_run)
        lines += [f"**ARINC live trial ledger** ${live['cost_usd']:.5f}", ""]
        for block in BLOCKS:
            entry = live["blocks"].get(block, {})
            attempts = entry.get("attempts", [])
            if attempts and "gates" in attempts[-1]:
                final = attempts[-1]
                observed_gates = final["gates"]
                evidence = f" · {sum(val == 'pass' for val in observed_gates.values())}/5 gates on the final proposal"
                if observed_gates["synthesis"] == "pass":
                    mapped = read(live_run.parent / block / f"attempt-{final['iteration']}.json")["gates"]["synthesis"]
                    evidence += f" · {mapped['luts']} LUT / {mapped['ffs']} FF"
            else:
                evidence = ""
            lines.append(f"- `{block}` · {entry.get('status', 'unavailable')} · {len(attempts)} proposal(s){evidence}")
        if live.get("error"):
            lines.extend(["", f"The live runner stopped with `{live['error']}`."])
        lines.append("")
    lines += ["**Scope** Protocol-model verification at the digital interface. FPGA timing, analog line validation, and physical board qualification are separate milestones.", ""]
    return "\n".join(lines), success


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mil", type=Path, required=True)
    parser.add_argument("--arinc", type=Path, required=True)
    parser.add_argument("--codec-run", type=Path)
    parser.add_argument("--live-run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report, passed = render(args.mil, args.arinc, args.codec_run, args.live_run)
    args.output.write_text(report, encoding="utf-8", newline="\n")
    raise SystemExit(int(not passed))
