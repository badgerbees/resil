"""Build a local provenance wiki from trusted summaries and trace metadata."""

import json
import re


SEEDS = (
    ("memory-packed-array", "z80_slice", "z80_regs", "targets/z80_slice/signoff.md",
     "Use an unpacked byte register array or flat vector. Yosys rejected a multidimensional packed declaration during formal elaboration. The replacement passed all five gates."),
    ("memory-formal-rx", "mil_std_1553b", "manchester_codec", "targets/mil_std_1553b/tests/manchester_codec/test_formal_verification.py",
     "Retain receive-sampling formal checks after a perfect scoreboard. The regression matched 931 simulation cycles before formal exposed the sampling error."),
)


def update(root, wiki):
    wiki.mkdir(parents=True, exist_ok=True)
    for key, target, block, source, lesson in SEEDS:
        if (root / source).is_file():
            (wiki / f"{key}.md").write_text(
                f"# {block}\n\nsource: tool_log\nprovenance: {source}\ntarget: {target}\n"
                f"block: {block}\nverified: 5/5 gates for the corrected candidate\n\n{lesson}\n", encoding="utf-8")
    ledgers = ((root / "logs/winning_traces.jsonl", "repo"), (wiki.parent / "winning_traces.jsonl", "lab"))
    for ledger, scope in ledgers:
        if ledger.is_file():
            import_ledger(ledger, scope, wiki)


def import_ledger(ledger, scope, wiki):
    with ledger.open(encoding="utf-8") as stream:
        for counter, line in enumerate(stream, 1):
            record = json.loads(line)
            target, block = record["target_name"], record["subblock_name"]
            if not all(re.fullmatch(r"[a-z0-9_]+", name) for name in (target, block)):
                continue
            metrics = record["metrics"]
            proven = (metrics.get("lint_errors") == 0 and metrics.get("match_pct") == 100
                      and metrics.get("formal_status") == "pass" and metrics.get("luts") is not None
                      and metrics.get("reward", 0) >= 150)
            status = "5/5 gates" if proven else "partial result"
            (wiki / f"trace-{scope}-{target}-{block}-{counter}.md").write_text(
                f"# {block}\n\nsource: tool_log\nprovenance: {scope} winning_traces.jsonl line {counter}\n"
                f"target: {target}\nblock: {block}\nverified: {status}\n\n"
                f"RTL mapping LUT/FF {metrics.get('luts')}/{metrics.get('ffs')}. Reward {metrics.get('reward')}.\n",
                encoding="utf-8")


def recall(wiki, target, block):
    # Only curated lessons enter model context. Trace rows are browsable provenance.
    lessons = [p.read_text(encoding="utf-8") for p in sorted(wiki.glob("memory-*.md"))]
    return sorted(lessons, key=lambda text: (f"block: {block}\n" in text, f"target: {target}\n" in text),
                  reverse=True)[:2]
