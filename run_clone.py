"""Run an isolated, budgeted reconstruction trial against the Manchester codec model."""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import sentry_tracing
from agents.planner import build_prefix
from agents.proposer import candidate_source, repair_request
from agents.reporter import write_signoff
from agents.router import BudgetExceededError, CostLedger, MaxRetriesError, OpenAITransport, ProviderError, Router, UTILITY
from env.verifier import DEFAULT_FIXTURE, SPEC, TARGET, load_fixture
from targets.mil_std_1553b.tests.manchester_codec.vectors import directed_scenarios


ROOT = Path(__file__).resolve().parent
BLOCK = "manchester_codec"
TESTS = TARGET / "tests" / BLOCK
RECOVERY = f"targets/mil_std_1553b/spec/{BLOCK}/fixtures/reset_recovery.json"


class DockerBenchmark:
    def __init__(self, image, work):
        self.command = ["docker", "run", "--rm", "--network", "none", "--read-only",
                        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                        "--tmpfs", "/tmp:rw,exec", "-e", "CCACHE_DISABLE=1", "-e", "PYTHONDONTWRITEBYTECODE=1"]
        self.image = image
        self.mounts = [ROOT / "env", SPEC, TESTS / "codec_bench.py", TESTS / "vectors.py", TESTS / "formal"]
        self.reference = work / "reference.json"
        self.formal_model = work / "reference.il"
        self.source = work / f"{BLOCK}.sv"

    def _run(self, mounts, args, *, attempt=None):
        observed = attempt is not None and sentry_tracing.active()
        if observed:
            from openclaw_integration.boundary import collect

            observer = ROOT / "openclaw_integration" / "observe.py"
            mounts = [*mounts, (observer, "/workspace/resil_lab_observe.py")]
        paths = []
        for local, container in mounts:
            paths.extend(["--mount", f"type=bind,source={local},target={container},readonly"])
        if observed:
            command = [*self.command, *paths, self.image, "python", "-m", "resil_lab_observe",
                       "mil_std_1553b", BLOCK, "clone"]
            with sentry_tracing.gate_spans(BLOCK, attempt) as trace:
                return collect(command, trace, timeout=240)
        command = [*self.command, *paths, self.image, "python", "-m", "env.legacy_env", *args,
                   "--fixture", RECOVERY]
        response = subprocess.run(command, text=True, encoding="utf-8", capture_output=True, timeout=240)
        try:
            result = json.loads(response.stdout)
        except (ValueError, TypeError):
            raise RuntimeError(f"Offline verification container failed (exit {response.returncode}): "
                               f"{response.stderr.strip()[:500]}") from None
        if response.returncode not in (0, 1):
            raise RuntimeError(f"Offline verification container returned {response.returncode}")
        return result

    def _public_mounts(self):
        return [(item, f"/workspace/{item.relative_to(ROOT).as_posix()}") for item in self.mounts]

    def capture(self):
        private = TARGET / "oracle" / BLOCK
        parent = f"/workspace/{private.relative_to(ROOT).as_posix()}"
        evidence = self._run([*self._public_mounts(), (private, parent)], ["--capture-reference", "--include-formal-model"])
        reference = evidence["samples"]
        if not isinstance(reference, list) or not reference:
            raise RuntimeError("Reference probe did not return pin samples")
        self.reference.write_text(json.dumps(reference, separators=(",", ":")), encoding="utf-8")
        self.formal_model.write_text(evidence["formal_model"], encoding="utf-8")
        first, _ = load_fixture(DEFAULT_FIXTURE)
        examples = [("tx_one", first)]
        for name, vectors, _ in directed_scenarios():
            if name == "seeded_tx":
                break
            examples.append((name, vectors))
        start = 0
        samples = []
        for name, vectors in examples:
            rows = []
            previous = None
            for cycle, inputs in enumerate(vectors):
                current = (inputs, reference[start + cycle])
                if current != previous or cycle == len(vectors) - 1:
                    rows.append({"cycle": cycle, "inputs": current[0], "outputs": current[1]})
                previous = current
            samples.append({"scenario": name, "rows": rows})
            start += len(vectors)
        return samples

    def evaluate(self, source, attempt):
        self.source.write_text(source, encoding="utf-8")
        return self._run([*self._public_mounts(), (self.source, f"/candidate/{BLOCK}.sv"),
                          (self.reference, "/evidence/reference.json"), (self.formal_model, "/evidence/reference.il")],
                         ["--candidate", f"/candidate/{BLOCK}.sv", "--reference-trace", "/evidence/reference.json",
                          "--formal-model", "/evidence/reference.il"], attempt=attempt)


class ScriptedTransport:
    """Exercise the live routing protocol using public regression RTL and fake responses."""

    def __init__(self):
        public = (TESTS / "candidates" / "pass_candidate.sv").read_text(encoding="utf-8")
        fixed = public.replace("module pass_candidate", f"module {BLOCK}", 1)
        broken = fixed.replace("INVERT_SECOND_HALF = 1'b1", "INVERT_SECOND_HALF = 1'b0", 1)
        if fixed == broken:
            raise RuntimeError("The public scripted test candidate no longer has the expected fault control")
        self.replies = iter(["Check the public reset and half-bit timing examples.", broken, broken, fixed])

    def count(self, request):
        return sum(len(message["content"].encode()) for message in request["input"])

    def create(self, request):
        try:
            answer = next(self.replies)
        except StopIteration:
            raise ProviderError("Scripted responses exhausted before the benchmark passed") from None
        return {"status": "completed", "usage": {"input_tokens": self.count(request), "output_tokens": len(answer)},
                "output": [{"type": "message", "content": [{"type": "output_text", "text": answer}]}]}


def _utc_now():
    return datetime.now(timezone.utc)


def _api_key():
    value = os.environ.get("OPENAI_API_KEY", "").strip()
    if value:
        return value
    local = ROOT / ".env"
    if local.is_file():
        for line in local.read_text(encoding="utf-8-sig").splitlines():
            entry = re.fullmatch(r"\s*(?:export\s+)?OPENAI_API_KEY\s*=\s*([^\s]+)\s*(?:#.*)?", line)
            if entry:
                value = entry[1].strip("\"'")
    return value


def _metrics(result):
    gates = result["gates"]
    return {"lint_errors": gates["lint"].get("error_count"), "match_pct": gates["simulation"].get("match_pct"),
            "coverage_pct": gates["coverage"].get("line_pct"), "branch_pct": gates["coverage"].get("branch_pct"),
            "formal_status": gates["formal"]["status"], "luts": gates["synthesis"].get("luts"),
            "ffs": gates["synthesis"].get("ffs"), "reward": result["reward"]}


def _append_win(ledger, history, row):
    history.parent.mkdir(parents=True, exist_ok=True)
    with ledger.db:
        ledger.db.execute("BEGIN IMMEDIATE")
        with history.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(row, separators=(",", ":")) + "\n")


def _rejected(error):
    return {"status": "candidate_rejected", "reward": None, "error_hash": None, "trace_diff": None,
            "validation_error": str(error),
            "gates": {"lint": {"status": "skipped"},
                      "simulation": {"status": "skipped"}, "coverage": {"status": "skipped"},
                      "formal": {"status": "skipped"}, "synthesis": {"status": "skipped"}}}


def run(args):
    run_id = _utc_now().strftime("%Y%m%dT%H%M%S%fZ")
    mode = "scripted_demo" if args.demo else "live"
    with sentry_tracing.agent(run_id, args.target, mode) as span:
        result = _run_trial(args, run_id, mode)
        sentry_tracing.finish_run(span, result["status"], result["cost_usd"])
        return result


def _run_trial(args, run_id, mode):
    transport = ScriptedTransport() if args.demo else OpenAITransport(_api_key())
    destination = args.output / run_id
    destination.mkdir(parents=True)
    ledger = CostLedger(None if args.demo else ROOT / "logs" / "api-budget.sqlite3")
    history = destination / "winning_traces.jsonl" if args.demo else ROOT / "logs" / "winning_traces.jsonl"
    router = Router(transport, ledger, run_id, BLOCK)
    summary = {"run_id": run_id, "mode": mode, "status": "error", "target": args.target, "subblock": BLOCK, "attempts": []}
    best_rank = (False, float("-inf"))
    previous_code = previous_result = None
    try:
        with TemporaryDirectory(prefix="resil-clone-") as temp:
            benchmark = DockerBenchmark(args.image, Path(temp))
            published = benchmark.capture()
            prefix = build_prefix((SPEC / "port_spec.md").read_text(encoding="utf-8"),
                                  (SPEC / "coverage.yml").read_text(encoding="utf-8"), published)
            plan = router.plan(prefix, "Summarize the public bit-timing, reset, and receive behaviors to exercise. "
                                      "Return at most five short test-planning bullets instead of RTL.")
            summary["planner_model"] = UTILITY
            while True:
                proposal = router.propose(prefix, repair_request(plan.text, previous_code, previous_result))
                iteration = len(summary["attempts"])
                try:
                    source = candidate_source(proposal.text)
                except ValueError as error:
                    source, result = proposal.text, _rejected(error)
                else:
                    result = benchmark.evaluate(source, iteration + 1)
                metrics = _metrics(result)
                summary["attempts"].append({"iteration": iteration, "model": proposal.model,
                                            "status": result["status"], **metrics, "error_hash": result["error_hash"]})
                (destination / f"attempt-{iteration}.sv").write_text(source, encoding="utf-8")
                (destination / f"attempt-{iteration}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
                if any(gate["status"] == "error" for gate in result["gates"].values()):
                    raise RuntimeError("Verifier reported a tool or reference error")
                rank = (result["status"] == "pass", result["reward"] if result["reward"] is not None else float("-inf"))
                if result["reward"] is not None and rank > best_rank:
                    best_rank = rank
                    _append_win(ledger, history, {
                        "timestamp": _utc_now().isoformat(), "run_id": run_id, "mode": mode,
                        "target_name": args.target, "subblock_name": BLOCK, "iteration": iteration,
                        "model_used": proposal.model, "cost_usd": 0.0 if args.demo else proposal.cost_usd,
                        "trace_diff": previous_result["trace_diff"] if previous_result else None,
                        "failing_sv": previous_code, "repair_sv": source, "metrics": metrics,
                        "error_hash": result["error_hash"],
                    })
                    summary["best_iteration"] = iteration
                    write_signoff(destination / "signoff.md", result, source.encode("utf-8"),
                                  cost_usd=0.0 if args.demo else ledger.run_total(run_id))
                if result["status"] == "pass":
                    summary["status"] = "pass"
                    (destination / f"{BLOCK}.sv").write_text(source, encoding="utf-8")
                    break
                if result["gates"]["coverage"]["status"] == "fail":
                    summary.update(status="coverage_gap", uncovered_bins=result["gates"]["coverage"].get("uncovered_bins"))
                    break
                router.record_failure(proposal.model, result["error_hash"])
                previous_code, previous_result = source, result
    except (BudgetExceededError, MaxRetriesError, ProviderError, RuntimeError, subprocess.TimeoutExpired) as error:
        summary.update(error=type(error).__name__, detail=str(error))
    finally:
        summary["cost_usd"] = 0.0 if args.demo else ledger.run_total(run_id)
        if args.demo:
            summary["simulated_cost_usd"] = ledger.run_total(run_id)
        ledger.close()
        summary["artifacts"] = str(destination.resolve())
        (destination / "run.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("mil_std_1553b",), default="mil_std_1553b")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true", help="Run the offline regression using scripted public candidates")
    mode.add_argument("--live", action="store_true", help="Allow budgeted OpenAI API requests")
    parser.add_argument("--image", default="resil:phase1")
    parser.add_argument("--output", type=Path, default=ROOT / "logs" / "runs")
    try:
        result = run(parser.parse_args())
    except (OSError, ProviderError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return int(result["status"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
