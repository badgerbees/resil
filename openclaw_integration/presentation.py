"""Render the chat summary and standalone viewer from the same recorded job."""

from html import escape


GATE_NAMES = {
    "lint": "Lint",
    "simulation": "Simulation",
    "coverage": "Coverage",
    "formal": "Formal",
    "synthesis": "Synthesis",
}
STATUS_LABELS = {
    "pass": "Passed",
    "fail": "Failed",
    "error": "Error",
    "queued": "Queued",
    "running": "Running",
    "paused_budget": "Paused for budget",
    "needs_reference": "Reference needed",
    "pending": "Pending",
    "skipped": "Skipped",
}


def target_name(job):
    return {
        "z80_slice": "Z80 execution slice",
        "arinc_429": "ARINC 429",
        "mil_std_1553b": "MIL-STD-1553B",
    }.get(job["target"], job["target"])


def count_passes(row):
    return sum(row["gates"].get(gate) == "pass" for gate in GATE_NAMES)


def boundary_checks(job):
    audit = job.get("boundary", {})
    checks = []
    if all(audit.get(operation, {}).get("status") == "blocked" for operation in ("read", "list", "write")):
        checks.append("Oracle access blocked")
    if audit.get("api_key") == "missing":
        checks.append("API key absent from sandbox")
    if audit.get("network", {}).get("status") == "blocked":
        checks.append("Candidate network probe blocked")
    if audit.get("proof", {}).get("result") == "within_boundary":
        checks.append("Policy proof within boundary")
    return checks


def summary(job):
    state = job["status"]
    label = STATUS_LABELS.get(state, state)
    lines = [f"**{target_name(job)} · {label}**", ""]
    cost = f"API spend **${job['spent']:.5f}**"
    if job.get("reserved"):
        cost += f" · ${job['reserved']:.5f} reserved"
    lines += [f"Run `{job['id']}` · {job['mode'].capitalize()} · {cost}"]
    if state == "queued" and job["blocks"]:
        lines += ["", f"{len(job['blocks'])} blocks queued for verification."]
    elif job["blocks"]:
        lines.append("")
        for name, row in job["blocks"].items():
            count = count_passes(row)
            gates = row["gates"]
            issue = next((f"{label}: {STATUS_LABELS[gates[gate]].lower()}"
                          for gate, label in GATE_NAMES.items() if gates.get(gate) in ("fail", "error")), None)
            active = next((label for gate, label in GATE_NAMES.items() if gates.get(gate) == "running"), None)
            block_state = STATUS_LABELS.get(row["status"], row["status"])
            detail = issue or (f"{active} running" if active else block_state)
            progress = f"**{count}/{len(GATE_NAMES)} gates passed**"
            if count < len(GATE_NAMES):
                progress += f" · {detail}"
            lines.append(f"- `{name}` · {progress}")
    security = boundary_checks(job)
    if security:
        lines += ["", "**OpenShell** · " + " · ".join(security)]
    recalled = sum(bool(row.get("memory")) for row in job["blocks"].values())
    if recalled:
        lines += ["", f"Prior verification notes loaded for {recalled} of {len(job['blocks'])} blocks."]
    if job.get("reason"):
        lines += ["", job["reason"]]
    return "\n".join(lines)


def viewer(job):
    state = job["status"]
    blocks = job["blocks"]
    heading = escape(target_name(job))
    label = escape(STATUS_LABELS.get(state, state))
    tone = state if state in ("pass", "fail", "error") else "pending"
    gate_count = sum(count_passes(row) for row in blocks.values())
    block_count = sum(count_passes(row) == len(GATE_NAMES) for row in blocks.values())
    headers = "".join(f'<th scope="col">{name}</th>' for name in GATE_NAMES.values())
    rows = []
    memory = []
    for name, row in blocks.items():
        cells = []
        for gate in GATE_NAMES:
            gate_state = row["gates"].get(gate, "pending")
            gate_tone = gate_state if gate_state in ("pass", "fail", "error", "running") else "pending"
            gate_label = escape(STATUS_LABELS.get(gate_state, gate_state))
            mark = "✓" if gate_state == "pass" else "×" if gate_state in ("fail", "error") else "·"
            cells.append(f'<td><span class="pill {gate_tone}"><span aria-hidden="true">{mark}</span> {gate_label}</span></td>')
        mapping = row.get("result", {}).get("gates", {}).get("synthesis", {})
        footprint = "—"
        if mapping.get("status") == "pass" and {"luts", "ffs"} <= mapping.keys():
            footprint = f"{escape(str(mapping['luts']))} LUT / {escape(str(mapping['ffs']))} FF"
        rows.append(f'<tr><th scope="row"><code>{escape(name)}</code></th>{"".join(cells)}<td>{footprint}</td></tr>')
        if notes := row.get("memory"):
            body = "".join(f'<pre>{escape(note.strip())}</pre>' for note in notes)
            memory.append(f'<details><summary><code>{escape(name)}</code> <span>{len(notes)} notes</span></summary>{body}</details>')
    boundary = "".join(f'<li>{escape(item)}</li>' for item in boundary_checks(job))
    security = f'<section><h2>OpenShell evidence</h2><ul class="checks">{boundary}</ul></section>' if boundary else ""
    prior = f'<section><h2>Retrieved verification notes</h2>{"".join(memory)}</section>' if memory else ""
    reason = f'<p class="reason">{escape(job["reason"])}</p>' if job.get("reason") else ""
    table = "".join(rows) or '<tr><td colspan="7">No blocks scheduled.</td></tr>'
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{heading} | ReSil Lab verification</title>
  <style>{STYLES}</style>
</head>
<body>
  <main>
    <header>
      <p class="brand">ReSil Lab <span> / </span> Verification run</p>
      <span class="pill {tone} overall">{label}</span>
      <h1>{heading}</h1>
      <p class="metadata">{escape(job['mode'].capitalize())} run <code>{escape(job['id'])}</code></p>
    </header>
    <dl class="metrics">
      <div><dt>Gates passed</dt><dd>{gate_count}<small> / {len(blocks) * len(GATE_NAMES)}</small></dd></div>
      <div><dt>Blocks verified</dt><dd>{block_count}<small> / {len(blocks)}</small></dd></div>
      <div><dt>API spend</dt><dd>${job['spent']:.5f}</dd></div>
    </dl>
    {reason}
    <section>
      <h2>Verification by block</h2>
      <div class="table-wrap" tabindex="0" role="region" aria-label="Verification results">
        <table>
          <thead><tr><th scope="col">Block</th>{headers}<th scope="col">FPGA resources</th></tr></thead>
          <tbody>{table}</tbody>
        </table>
      </div>
    </section>
    {security}
    {prior}
  </main>
</body>
</html>
"""


STYLES = """
:root {
  color-scheme: dark;
  font-family: system-ui, sans-serif;
  color: #eef4fb;
  background: #101722;
  --panel: #182231;
  --line: #304156;
  --muted: #b2c1d2;
  --teal: #7de7c3;
}
* { box-sizing: border-box; }
body { margin: 0; }
main { max-width: 76rem; margin: auto; padding: clamp(1rem, 3vw, 2.75rem); }
header { position: relative; border-top: 3px solid var(--teal); padding-top: 1rem; }
.brand { margin: 0 0 1.1rem; color: var(--teal); font-size: .83rem; font-weight: 700; letter-spacing: .06em; }
.brand span { color: var(--muted); margin: 0 .3rem; }
h1 { margin: 0; font-size: clamp(1.85rem, 5vw, 3.25rem); letter-spacing: -.045em; line-height: 1.06; }
.metadata { margin: .65rem 0 1.35rem; color: var(--muted); }
.metadata code { margin-left: .45rem; }
.overall { position: absolute; top: .9rem; right: 0; }
.metrics { margin: 0; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .7rem; }
.metrics div { background: var(--panel); border: 1px solid var(--line); border-radius: .65rem; padding: .85rem 1rem; }
dt { color: var(--muted); font-size: .8rem; }
dd { margin: .2rem 0 0; font-size: clamp(1.1rem, 3vw, 2.15rem); font-weight: 750; font-variant-numeric: tabular-nums; }
dd small { font-size: .58em; color: var(--muted); }
section { margin-top: 1.4rem; }
h2 { font-size: 1.05rem; margin: 0 0 .6rem; }
.table-wrap { overflow-x: auto; border: 1px solid var(--line); border-radius: .65rem; }
table { border-collapse: collapse; width: 100%; background: var(--panel); white-space: nowrap; text-align: left; }
th, td { padding: .66rem clamp(.5rem, 1vw, .9rem); }
thead { color: var(--muted); font-size: .76rem; }
tbody tr { border-top: 1px solid var(--line); }
tbody th { font-weight: 600; }
td:last-child { color: var(--muted); font-size: .82rem; font-variant-numeric: tabular-nums; }
.pill { display: inline-block; padding: .23rem .45rem; border-radius: .35rem; font-size: .74rem; font-weight: 650; }
.pill.pass { color: #a2f5d5; background: #174438; }
.pill.fail, .pill.error { color: #ffd4d4; background: #5a3038; }
.pill.running { color: #ffe3a8; background: #514124; }
.pill.pending { color: #dae3f0; background: #344254; }
.checks { display: flex; flex-wrap: wrap; gap: .45rem 1.25rem; padding: .85rem 1rem; margin: 0;
          list-style: none; background: var(--panel); border: 1px solid var(--line); border-radius: .65rem; }
.checks li { font-size: .84rem; }
.checks li::before { content: "✓"; color: var(--teal); margin-right: .45rem; }
details { padding: .6rem 0; border-bottom: 1px solid var(--line); }
summary { cursor: pointer; }
summary span { margin-left: .5rem; color: var(--muted); font-size: .82rem; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; color: var(--muted); font-size: .8rem; }
.reason { padding: .75rem; border-left: 3px solid #ffd4d4; }
@media (max-width: 450px) {
  .metrics { gap: .35rem; }
  .metrics div { padding: .6rem .48rem; }
  .overall { position: static; margin-bottom: .5rem; }
}
"""
