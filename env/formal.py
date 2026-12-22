"""Trusted codec formal build, bounded witness handling, and SBY verdicts."""

import re
import shutil
import subprocess
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

from env.cex_slicer import slice_formal_vcd


FORMAL_DEPTH = 56
COVER_DEPTH = 101
ASSUMPTION = "One clock; rst_n low at the first sampled edge; inputs unrestricted afterward."
PROPERTIES = ["same_tx", "same_rx_valid", "same_rx_bit", "reset_clears", "rx_pulses"]
COVERS = ["reset_exit", "tx_active", "tx_falls", "rx_one", "rx_zero"]


def compile_reference(source):
    """Compile the private model inside the trusted reference container."""
    with TemporaryDirectory(prefix="resil-formal-model-") as tmp:
        work = Path(tmp)
        staged = work / "model.sv"
        output = work / "reference.il"
        shutil.copyfile(source, staged)
        command = (f"read_verilog -sv {staged.name}; hierarchy -check -top manchester_codec_oracle; "
                   f"proc; opt; write_rtlil {output.name}")
        try:
            result = subprocess.run(["yosys", "-Q", "-T", "-q", "-p", command], cwd=work, capture_output=True,
                                    timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("Private reference formal compilation did not complete.") from None
        if result.returncode or not output.is_file():
            raise ValueError("Private reference formal compilation failed.")
        return output.read_text(encoding="utf-8")


def run_formal(sources, top, work, formal_assets, reference_model):
    work.mkdir()
    (work / "reference.il").write_text(reference_model, encoding="utf-8")
    shutil.copyfile(formal_assets / "miter.sv", work / "miter.sv")
    names = [source.name for source in sources]
    if "miter.sv" in names:
        raise ValueError("Candidate source conflicts with the formal harness filename.")
    for source in sources:
        shutil.copyfile(source, work / source.name)
    template = Template((formal_assets / "codec.sby.in").read_text(encoding="utf-8"))
    script = work / "codec.sby"
    script.write_text(template.substitute(top=top, sources=" ".join(names), source_list="\n".join(names),
                                          proof_depth=FORMAL_DEPTH, cover_depth=COVER_DEPTH), encoding="utf-8")

    try:
        completed = subprocess.run(["sby", script.name], cwd=work, capture_output=True, text=True,
                                   timeout=100, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {"status": "error", "diagnostics": ["SymbiYosys did not complete."]}, None, None

    stages = {}
    for task in ("prove", "cover"):
        folder = work / f"codec_{task}"
        status_file = folder / "status"
        status = status_file.read_text().split()[0].lower() if status_file.is_file() else "error"
        output = folder / "logfile.txt"
        log = output.read_text(encoding="utf-8", errors="replace") if output.is_file() else ""
        stages[task] = {"status": status}
        engine = re.search(r"summary: engine_\d+ \(([^)]+)\) returned pass", log, re.IGNORECASE)
        if engine:
            stages[task]["engine"] = engine[1]
        traces = sorted(folder.glob("engine_*/trace*.vcd"))
        if task == "cover":
            stages[task]["reached"] = sorted(set(re.findall(r"reached cover statement codec_formal\.(\w+)", log)))
            if status == "pass" and (not traces or set(stages[task]["reached"]) != set(COVERS)):
                stages[task]["status"] = "error"

    proven = stages["prove"]["status"] == "pass"
    covered = stages["cover"]["status"] == "pass"
    fail = any(stage["status"] in ("fail", "unknown") for stage in stages.values())
    status = "pass" if proven and covered and completed.returncode == 0 else "fail" if fail else "error"
    result = {"status": status, "depth": COVER_DEPTH, "assumption": ASSUMPTION, "properties": PROPERTIES,
              "cover_goals": COVERS, **stages}
    if status != "pass":
        result["diagnostics"] = [f"SymbiYosys prove {stages['prove']['status']}; cover {stages['cover']['status']}."]
    if stages["prove"]["status"] == "fail":
        # Induction traces may start in unreachable states. Only use reachable BMC witnesses.
        for witness in sorted((work / "codec_prove").glob("engine_*/trace.vcd")):
            diff, signature = slice_formal_vcd(witness)
            if diff:
                return result, diff, signature
    return result, None, None
