"""Export evidence-backed controller schematics, a Markdown sign-off, and the viewer."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil


ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "targets" / "mil_std_1553b"
TOP = "mil_std_1553b_top"
BLOCKS = ("manchester_codec", "word_framer_parity", "csr_regfile", "bc_rt_fsm", TOP)
GATES = ("lint", "simulation", "coverage", "formal", "synthesis")
LABELS = {
    "manchester_codec": "Manchester codec\nTX and RX lanes",
    "word_framer_parity": "Word framing\nand parity",
    "csr_regfile": "Host registers\nand command classification",
    "bc_rt_fsm": "BC / RT control\nand response timer",
    "transport": "Top-level transport\nSync, shifting, and timing",
    "pins": "External pins\nDigital link and host",
}


def hierarchy_graph(netlist):
    """Group the Yosys hierarchy by module type, keeping shared wire directions."""
    module = json.loads(netlist.read_text(encoding="utf-8"))["modules"][TOP]
    drivers = {}
    consumers = {}

    def connect(bits, group, store):
        for bit in bits:
            if type(bit) is int:
                store.setdefault(bit, set()).add(group)

    for port in module["ports"].values():
        connect(port["bits"], "pins", drivers if port["direction"] == "input" else consumers)
    for cell in module["cells"].values():
        group = cell["type"] if cell["type"] in LABELS else "transport"
        for pin, bits in cell["connections"].items():
            direction = cell["port_directions"][pin]
            connect(bits, group, drivers if direction == "output" else consumers)

    links = {}
    for bit in drivers.keys() & consumers.keys():
        for source in drivers[bit]:
            for sink in consumers[bit] - {source}:
                links[(source, sink)] = links.get((source, sink), 0) + 1
    lines = ['digraph controller {', '  rankdir=LR; bgcolor="#f5f6f8"; pad=0.24; nodesep=0.5; ranksep=0.75;',
             '  node [shape=box,style="rounded,filled",fillcolor="#e1ecf8",color="#7993af",fontname="sans-serif",fontsize=14,margin="0.20,0.13"];',
             '  edge [color="#496780",fontname="sans-serif",fontsize=10,arrowsize=0.65];']
    for name, label in LABELS.items():
        lines.append(f"  {name} [label={json.dumps(label)}];")
    for (source, sink), count in sorted(links.items()):
        lines.append(f'  {source} -> {sink} [label="{count} bits"];')
    return "\n".join([*lines, "}", ""])


def schematics(output):
    with TemporaryDirectory(prefix="resil-schematic-") as tmp:
        work = Path(tmp)
        files = sorted((TARGET / "rtl").glob("*.sv"))
        for source in files:
            shutil.copyfile(source, work / source.name)
        sources = " ".join(source.name for source in files)
        scripts = {
            "controller-hierarchy": f"read_verilog -sv {sources}; hierarchy -check -top {TOP}; proc; opt; "
                                    "write_json hierarchy.json",
            "controller-gates": f"read_verilog -sv {sources}; synth_ice40 -top {TOP}; "
                                f"show -format dot -viewer none -prefix controller-gates {TOP}",
            "codec-gates": "read_verilog -sv manchester_codec.sv; synth_ice40 -top manchester_codec; "
                           "show -format svg -viewer none -prefix codec-gates manchester_codec",
        }
        for name, script in scripts.items():
            subprocess.run(["yosys", "-Q", "-T", "-q", "-p", script], cwd=work, check=True, timeout=90)
            if name == "controller-hierarchy":
                (work / f"{name}.dot").write_text(hierarchy_graph(work / "hierarchy.json"), encoding="utf-8")
                subprocess.run(["dot", "-Tsvg", f"{name}.dot", "-o", f"{name}.svg"], cwd=work, check=True, timeout=30)
            elif name == "controller-gates":
                # Use scalable layout for the flattened graph. Hierarchy and
                # codec views keep the more legible layered DOT layout.
                subprocess.run(["sfdp", "-Goverlap=prism", "-Gsplines=line", "-Tsvg", f"{name}.dot",
                                "-o", f"{name}.svg"], cwd=work, check=True, timeout=90)
            shutil.copyfile(work / f"{name}.svg", output / f"{name}.svg")


def _json(path):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path is not None and path.is_file() else None


def export(output, codec_run=None, codec_failure=None):
    output.mkdir(parents=True, exist_ok=True)
    blocks = {block: _json(output / f"{block}.json") for block in BLOCKS}
    data = {"blocks": blocks, "traces": _json(output / "pin-traces.json") or {},
            "codec_run": _json(codec_run), "codec_failure": _json(codec_failure)}
    passed = all(result and all(result[gate]["status"] == "pass" for gate in GATES) for result in blocks.values())
    data["status"] = "pass" if passed else "incomplete"
    overview = (TARGET / "demo" / "controller_viewer.html").read_text(encoding="utf-8")
    payload = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    (output / "viewer.html").write_text(overview.replace("__RESIL_EVIDENCE__", payload), encoding="utf-8")

    rows = []
    for block, result in blocks.items():
        statuses = [result.get(name, {}).get("status", "missing") if result else "missing" for name in GATES]
        resources = result.get("synthesis", {}) if result else {}
        area = f"{resources['luts']} LUT / {resources['ffs']} FF" if "luts" in resources else "Unavailable"
        rows.append("| " + " | ".join([block, *statuses, area]) + " |")
    links = " · ".join(f"[{name}](./{filename})" for name, filename in (
        ("Evidence viewer", "viewer.html"), ("Controller hierarchy", "controller-hierarchy.svg"),
        ("Controller gates", "controller-gates.svg"), ("Codec gates", "codec-gates.svg")))
    transfer = data["traces"].get("valid_transfer", {})
    timeout = data["traces"].get("missing_rt", {})
    timing = "Timing evidence unavailable."
    if transfer.get("response_cycles") is not None and timeout.get("timeout_cycles") is not None:
        timing = (f"The BC-to-RT loopback recorded {transfer['response_cycles']} clocks from payload parity midpoint to "
                  f"status sync midpoint, and {timeout['timeout_cycles']} clocks for a muted response. A parity-corrupted "
                  "payload set the RT message-error flag and suppressed status.")
    title = "PASS" if passed else "INCOMPLETE"
    report = ["# ReSil digital controller sign-off", "", f"**Benchmark verdict** {title}", "",
              "**Scope** One addressed BC-to-RT data word at a qualified digital receive-sync boundary. "
              "The reference is a protocol model. Electrical validation, FPGA timing closure, and physical qualification are pending.",
              "", "| Unit | Lint | Simulation | Coverage | Formal | Synthesis | iCE40 area |",
              "| --- | --- | --- | --- | --- | --- | --- |", *rows, "", timing, "",
              "**Formal scope** Block pin equivalence to the individual reference models. The integrated proof covers reset, "
              "transmit output gating, marker separation, and event exclusivity.", "", links, ""]
    (output / "signoff.md").write_text("\n".join(report), encoding="utf-8")
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--codec-run", type=Path)
    parser.add_argument("--codec-failure", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    schematics(args.output)
    raise SystemExit(not export(args.output, args.codec_run, args.codec_failure))
