"""Run the unmodified ReSil model router against the ARINC target adapter."""

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import sentry_tracing
from agents.proposer import candidate_source, repair_request
from agents.router import BudgetExceededError, CostLedger, MaxRetriesError, OpenAITransport, ProviderError, Router
from run_clone import _api_key, _append_win
from targets.arinc_429.bench import BLOCKS, CONTRACT, TARGET
from targets.arinc_429.tests.vectors import replay


ROOT = TARGET.parents[1]
SHARED_TESTS = ROOT / "targets/mil_std_1553b/tests/manchester_codec"


class IsolatedArinc:
    def __init__(self, work):
        self.work = work
        self.sources = (ROOT / "env", SHARED_TESTS / "codec_bench.py", SHARED_TESTS / "vectors.py",
                        TARGET / "bench.py", TARGET / "spec", TARGET / "tests")

    def execute(self, block, extra_mounts, args):
        command = ["docker", "run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL",
                   "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,exec", "-e", "CCACHE_DISABLE=1",
                   "-e", "PYTHONDONTWRITEBYTECODE=1"]
        mounts = [(source, f"/workspace/{source.relative_to(ROOT).as_posix()}") for source in self.sources]
        for source, destination in (*mounts, *extra_mounts):
            command += ["--mount", f"type=bind,source={source},target={destination},readonly"]
        command += ["resil:phase1", "python", "-m", "targets.arinc_429.bench", "--block", block, *args]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=210, check=False)
        try:
            return json.loads(result.stdout)
        except ValueError:
            raise RuntimeError(f"Trusted ARINC job did not return JSON (exit {result.returncode})") from None

    def public_probe(self, block):
        private = TARGET / "oracle" / block
        bundle = self.execute(block, [(private, f"/workspace/{private.relative_to(ROOT).as_posix()}")], ["--capture"])
        (self.work / f"{block}.json").write_text(json.dumps(bundle), encoding="utf-8")
        vectors, _, _ = replay(block)
        first = (0, 1, 5, 6, 10, 11, 15, 16, 20, 21, 31, 71, 76, 81, 86, 91, 305, 311, 316, 320, 321, 359, 360, 361)
        events = [cycle for cycle, sample in enumerate(bundle["samples"])
                  if any(sample.get(flag, 0) for flag in ("parity_err", "line_err"))][:8]
        return [{"cycle": cycle, "input": vectors[cycle], "output": bundle["samples"][cycle]}
                for cycle in sorted(set(first) | set(events))]

    def grade(self, block, source, attempt=None):
        path = self.work / f"{block}.sv"
        path.write_text(source, encoding="utf-8")
        if sentry_tracing.active():
            from openclaw_integration.boundary import grade

            return grade(ROOT, ROOT / "openclaw_integration", "arinc_429", block,
                         path, self.work / f"{block}.json", attempt=attempt)
        return self.execute(block, [(path, f"/candidate/{block}.sv"),
                                    (self.work / f"{block}.json", "/evidence/reference.json")],
                            ["--candidate", f"/candidate/{block}.sv", "--bundle", "/evidence/reference.json"])


def prompt(block, samples):
    return (f"Implement one self-contained synthesizable SystemVerilog module named {block}. "
            "Return just the source. Use the public contract and sampled input/output observations. "
            "A deterministic offline verifier grades all candidates. Keep the port names and widths exact. "
            "Use explicit counter widths, use every input or name intentionally unused bits with an unused_ prefix, "
            "and avoid system tasks other than compile-time operations, file I/O, and preprocessor directives.\n\n"
            f"Port map: {json.dumps(BLOCKS[block], sort_keys=True)}\n"
            f"{(TARGET / 'spec' / 'port_spec.md').read_text(encoding='utf-8')}\n"
            f"Public probe samples: {json.dumps(samples, separators=(',', ':'))}")


def run(attempts, output):
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    with sentry_tracing.agent(run_id, CONTRACT["target"], "live") as span:
        summary = _run_trial(attempts, output, run_id)
        passed = set(summary["blocks"]) == set(BLOCKS) and all(
            row["status"] == "pass" for row in summary["blocks"].values()
        )
        sentry_tracing.finish_run(span, "pass" if passed else "fail", summary["cost_usd"])
        return summary


def _run_trial(attempts, output, run_id):
    transport = OpenAITransport(_api_key())
    ledger = CostLedger(ROOT / "logs" / "api-budget.sqlite3")
    output.mkdir(parents=True, exist_ok=True)
    summary = {"target": CONTRACT["target"], "run_id": run_id, "blocks": {}}
    try:
        with TemporaryDirectory(prefix="resil-arinc-trial-") as tmp:
            backend = IsolatedArinc(Path(tmp))
            for block in BLOCKS:
                router = Router(transport, ledger, run_id, block)
                block_dir = output / block
                block_dir.mkdir(exist_ok=True)
                events = []
                summary["blocks"][block] = {"status": "incomplete", "attempts": events}
                prefix = prompt(block, backend.public_probe(block))
                previous = prior = None
                best = float("-inf")
                for iteration in range(attempts):
                    completion = router.propose(prefix, repair_request("Follow the clock and digital RZ contract.", previous, prior))
                    try:
                        source = candidate_source(completion.text)
                    except ValueError as error:
                        events.append({"iteration": iteration, "model": completion.model, "status": "rejected",
                                       "diagnostics": [str(error)]})
                        router.record_failure(completion.model, None)
                        continue
                    result = backend.grade(block, source, iteration + 1)
                    (block_dir / f"attempt-{iteration}.sv").write_text(source, encoding="utf-8")
                    (block_dir / f"attempt-{iteration}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                    events.append({"iteration": iteration, "model": completion.model, "status": result["status"],
                                   "gates": {gate: row["status"] for gate, row in result["gates"].items()},
                                   "match_pct": result["gates"]["simulation"].get("match_pct"),
                                   "error_hash": result["error_hash"]})
                    if result["status"] == "pass" or result["reward"] > best:
                        best = result["reward"]
                        gates = result["gates"]
                        _append_win(ledger, ROOT / "logs" / "winning_traces.jsonl", {
                            "timestamp": datetime.now(timezone.utc).isoformat(), "run_id": run_id, "mode": "live",
                            "target_name": CONTRACT["target"], "subblock_name": block, "iteration": iteration,
                            "model_used": completion.model, "cost_usd": completion.cost_usd,
                            "trace_diff": prior["trace_diff"] if prior else None, "failing_sv": previous, "repair_sv": source,
                            "metrics": {"lint_errors": gates["lint"].get("error_count"),
                                        "match_pct": gates["simulation"].get("match_pct"),
                                        "coverage_pct": gates["coverage"].get("line_pct"),
                                        "formal_status": gates["formal"]["status"], "luts": gates["synthesis"].get("luts"),
                                        "ffs": gates["synthesis"].get("ffs"), "reward": result["reward"]},
                            "error_hash": result["error_hash"],
                        })
                    if result["status"] == "pass":
                        summary["blocks"][block]["status"] = "pass"
                        (block_dir / f"{block}.sv").write_text(source, encoding="utf-8")
                        break
                    if result["gates"]["coverage"]["status"] == "fail":
                        summary["blocks"][block]["status"] = "coverage_gap"
                        break
                    router.record_failure(completion.model, result["error_hash"])
                    previous, prior = source, result
    except (RuntimeError, ProviderError, BudgetExceededError, MaxRetriesError, subprocess.TimeoutExpired) as error:
        summary["error"] = str(error)
    finally:
        summary["cost_usd"] = ledger.run_total(run_id)
        ledger.close()
        (output / "live-run.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--attempts", type=int, choices=range(1, 10), default=2)
    parser.add_argument("--output", type=Path, default=ROOT / "logs" / "runs" / "arinc429-generalization" / "live")
    args = parser.parse_args()
    result = run(args.attempts, args.output)
    print(json.dumps(result, indent=2))
    raise SystemExit(int(set(result["blocks"]) != set(BLOCKS) or any(b["status"] != "pass" for b in result["blocks"].values())))
