"""Blind Z80 reconstruction with the shared model router and cost ledger."""

import argparse
import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import sentry_tracing
from agents.proposer import candidate_source
from agents.router import MAX_RETRIES_PER_SUBBLOCK, CostLedger, OpenAITransport, Router
from run_clone import _api_key, _append_win, _metrics, _rejected, _utc_now
from targets.z80_slice.bench import BLOCKS, TARGET


ROOT = TARGET.parents[1]
OUTPUT = ROOT / "logs" / "runs" / "z80-slice" / "live"


class TrustedZ80:
    def __init__(self, work):
        self.work = work
        codec = ROOT / "targets/mil_std_1553b/tests/manchester_codec"
        self.shared = (
            ROOT / "env", codec / "codec_bench.py", codec / "vectors.py",
            ROOT / "targets/arinc_429/tests/bench.py", TARGET / "bench.py",
            TARGET / "spec", TARGET / "tests/vectors.py", TARGET / "oracle/scoreboard.py",
        )

    def execute(self, block, mounts, args):
        command = ["docker", "run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL",
                   "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,exec",
                   "-e", "CCACHE_DISABLE=1", "-e", "PYTHONDONTWRITEBYTECODE=1"]
        common = [(p, f"/workspace/{p.relative_to(ROOT).as_posix()}") for p in self.shared]
        for source, target in (*common, *mounts):
            command += ["--mount", f"type=bind,source={source},target={target},readonly"]
        command += ["resil:phase1", "python", "-m", "targets.z80_slice.bench", "--block", block, *args]
        process = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=180, check=False)
        return process

    def capture(self, block):
        source = TARGET / "oracle" / block / f"{block}_oracle.sv"
        destination = f"/workspace/{source.relative_to(ROOT).as_posix()}"
        capture = self.execute(block, [(source, destination)], ["--capture"])
        if capture.returncode:
            raise RuntimeError(f"Trusted reference capture failed for {block} (exit {capture.returncode})")
        # Keep the compiled artifact opaque to the proposal loop.
        self.reference(block).write_text(capture.stdout, encoding="utf-8")

    def reference(self, block):
        return self.work / f"{block}.json"

    def grade(self, block, source, attempt=None):
        path = self.work / f"{block}.sv"
        path.write_text(source, encoding="utf-8")
        if sentry_tracing.active():
            from openclaw_integration.boundary import grade

            return grade(ROOT, ROOT / "openclaw_integration", "z80_slice", block,
                         path, self.reference(block), attempt=attempt)
        candidate = f"/candidate/{block}.sv"
        result = self.execute(block, [(path, candidate), (self.reference(block), "/evidence/reference.json")],
                              ["--candidate", candidate, "--bundle", "/evidence/reference.json"])
        try:
            return json.loads(result.stdout)
        except ValueError:
            raise RuntimeError(f"Trusted grading failed for {block} (exit {result.returncode})") from None


def prefix(block):
    public = [(TARGET / "spec" / name).read_text(encoding="utf-8") for name in ("port_spec.md", "ports.json")]
    return (
        f"Implement only the self-contained synthesizable SystemVerilog module {block}. "
        "Use the public contract below as the behavioral specification. "
        "Return only the module source. Use exactly the ports named in the JSON. "
        "Verilator -Wall treats width and unused-bit warnings as errors. Use explicitly sized arithmetic, "
        "and use an unused_ prefix for deliberately unused internal bits.\n\n" + "\n\n".join(public)
    )


def task(previous=None, result=None):
    if result is None:
        return "Implement the initial candidate."
    diff = result.get("trace_diff")
    if result.get("validation_error"):
        diff = "Expected a self-contained module. " + result["validation_error"]
    if result["gates"]["lint"]["status"] == "fail":
        lines = result["gates"]["lint"]["diagnostics"][:5]
        diff = "Expected clean lint. Observed:\n" + "\n".join(re.sub(r"/tmp/resil-z80-[^/]+/", "", line) for line in lines)
    formal_errors = result["gates"]["formal"].get("diagnostics", [])
    if not diff and formal_errors:
        diff = "Expected formal elaboration. Observed:\n" + "\n".join(formal_errors)
    return (
        f"Repair your previous candidate below and return the entire module.\n{previous}\n\n"
        f"Verifier diff: {diff or '(no pin mismatch reported)'}\n"
        f"Error hash: {result.get('error_hash') or '(none)'}"
    )


def reconstruct(backend, transport, ledger, run_id, block, attempts, output):
    router = Router(transport, ledger, run_id, block)
    static = prefix(block)
    previous = result = None
    events = []
    best = float("-inf")
    for iteration in range(attempts):
        completion = router.propose(static, task(previous, result))
        try:
            source = candidate_source(completion.text)
        except ValueError as error:
            source, grade = None, _rejected(error)
        else:
            grade = backend.grade(block, source, iteration + 1)
            (output / f"attempt-{iteration}.sv").write_text(source, encoding="utf-8")
        (output / f"attempt-{iteration}.json").write_text(json.dumps(grade, indent=2))
        events.append({"status": grade["status"], "model": completion.model, "cost_usd": completion.cost_usd,
                       "gates": {name: info["status"] for name, info in grade["gates"].items()},
                       "metrics": _metrics(grade), "error_hash": grade["error_hash"]})
        if grade["reward"] is not None and (grade["status"] == "pass" or grade["reward"] > best):
            best = grade["reward"]
            _append_win(ledger, ROOT / "logs" / "winning_traces.jsonl", {
                "timestamp": _utc_now().isoformat(), "run_id": run_id, "mode": "live", "target_name": "z80_slice",
                "subblock_name": block, "iteration": iteration, "model_used": completion.model,
                "cost_usd": completion.cost_usd, "trace_diff": result.get("trace_diff") if result else None,
                "failing_sv": previous, "repair_sv": source, "metrics": _metrics(grade), "error_hash": grade["error_hash"],
            })
        print(f"{block} proposal {iteration + 1}: {events[-1]['gates']}", flush=True)
        if grade["status"] == "pass":
            (output / f"{block}.sv").write_text(source, encoding="utf-8")
            break
        if grade["gates"]["coverage"]["status"] == "fail":
            break
        router.record_failure(completion.model, grade["error_hash"])
        previous, result = source, grade
    return {"status": events[-1]["status"], "attempts": events}


def run(attempts, output):
    run_id = _utc_now().strftime("%Y%m%dT%H%M%S%fZ")
    with sentry_tracing.agent(run_id, "z80_slice", "live") as span:
        summary = _run_trial(attempts, output, run_id)
        passed = set(summary["blocks"]) == set(BLOCKS) and all(
            row["status"] == "pass" for row in summary["blocks"].values()
        )
        sentry_tracing.finish_run(span, "pass" if passed else "fail", summary["cost_usd"])
        return summary


def _run_trial(attempts, output, run_id):
    transport = OpenAITransport(_api_key())
    ledger = CostLedger(ROOT / "logs" / "api-budget.sqlite3")
    summary = {"target": "z80_slice", "run_id": run_id, "blocks": {}}
    output.mkdir(parents=True, exist_ok=True)
    try:
        with TemporaryDirectory(prefix="resil-z80-trial-") as tmp:
            backend = TrustedZ80(Path(tmp))
            for block in BLOCKS:
                block_dir = output / block
                block_dir.mkdir(exist_ok=True)
                backend.capture(block)
                summary["blocks"][block] = reconstruct(backend, transport, ledger, run_id, block, attempts, block_dir)
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        summary["error"] = str(error)
    finally:
        summary["cost_usd"] = ledger.run_total(run_id)
        ledger.close()
        (output / "live-run.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--attempts", type=int, choices=range(1, MAX_RETRIES_PER_SUBBLOCK + 2), default=4)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    options = parser.parse_args()
    summary = run(options.attempts, options.output)
    print(json.dumps(summary, indent=2))
    raise SystemExit(int(set(summary["blocks"]) != set(BLOCKS) or
                         any(row["status"] != "pass" for row in summary["blocks"].values())))
