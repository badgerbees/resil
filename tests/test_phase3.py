import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agents.planner import build_prefix
from agents.proposer import candidate_source
from agents.router import (DEFAULT, ESCALATION, MAX_RETRIES_PER_SUBBLOCK, UTILITY, BudgetExceededError,
                           CostLedger, MaxRetriesError, ProviderError, Router)


class Transport:
    def __init__(self):
        self.requests = []

    def count(self, request):
        return 100

    def create(self, request):
        self.requests.append(request)
        return {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "candidate"}]}],
            "usage": {"input_tokens": 100, "output_tokens": 12,
                      "input_tokens_details": {"cached_tokens": 50, "cache_write_tokens": 20}}}


class RouterTest(unittest.TestCase):
    def setUp(self):
        self.ledger = CostLedger()
        self.addCleanup(self.ledger.close)
        self.transport = Transport()
        self.router = Router(self.transport, self.ledger, "run", "codec")

    def test_rates_apply_cache_usage_and_keep_prefix_byte_identical(self):
        self.assertEqual(self.router.plan("public context", "plan").cost_usd, 0.000012)
        self.router.propose("public context", "first")
        self.router.propose("public context", "repair")
        self.assertEqual([r["model"] for r in self.transport.requests], [UTILITY, DEFAULT, DEFAULT])
        self.assertEqual([r["input"][0] for r in self.transport.requests],
                         [{"role": "developer", "content": "public context"}] * 3)
        self.assertTrue(all("tools" not in request for request in self.transport.requests))

    def test_only_consecutive_default_hash_duplicates_escalate(self):
        for signature in ("one", None, "one", "two", "two"):
            current = self.router.propose("prefix", "task")
            self.assertEqual(current.model, DEFAULT)
            self.router.record_failure(current.model, signature)
        escalated = self.router.propose("prefix", "task")
        self.assertEqual(escalated.model, ESCALATION)
        self.router.record_failure(ESCALATION, "two")
        self.assertEqual(self.router.propose("prefix", "task").model, DEFAULT)

    def test_one_initial_proposal_plus_eight_retries(self):
        for _ in range(1 + MAX_RETRIES_PER_SUBBLOCK):
            self.router.propose("prefix", "task")
        with self.assertRaises(MaxRetriesError):
            self.router.propose("prefix", "task")
        self.assertEqual(len(self.transport.requests), 9)

    def test_preflight_prevents_submission_when_subblock_budget_is_exhausted(self):
        self.ledger.reserve("run", "codec", DEFAULT, 2_500_000_000)
        with self.assertRaisesRegex(BudgetExceededError, "sub-block"):
            self.router.propose("prefix", "task")
        self.assertEqual(self.transport.requests, [])

    def test_run_and_project_caps_are_independent_and_persist(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.sqlite3"
            ledger = CostLedger(path)
            for block in ("codec", "framer"):
                ledger.reserve("first", block, DEFAULT, 2_500_000_000)
            with self.assertRaisesRegex(BudgetExceededError, "run"):
                ledger.reserve("first", "other", DEFAULT, 1)
            for run in range(29):
                ledger.reserve(str(run), "codec", DEFAULT, 2_500_000_000)
            ledger.reserve("last", "codec", DEFAULT, 500_000_000)
            ledger.close()
            reopened = CostLedger(path)
            try:
                with self.assertRaisesRegex(BudgetExceededError, "project"):
                    reopened.reserve("new", "codec", DEFAULT, 1)
            finally:
                reopened.close()

    def test_uncertain_submission_keeps_budget_reserved(self):
        def failed(_):
            raise ProviderError("No response")

        self.transport.create = failed
        with self.assertRaises(ProviderError):
            self.router.propose("prefix", "task")
        self.assertGreater(self.ledger.run_total("run"), 0)


class PublicEvidenceTest(unittest.TestCase):
    def test_prefix_contains_observations_and_interface_but_not_reference_notes(self):
        spec = "| clk | 1 | in | clock |\nHidden implementation notes here"
        prefix = build_prefix(spec, '{"required_bins": []}', [{"cycle": 0}])
        self.assertIn("clk | 1 | in", prefix)
        self.assertIn(json.dumps([{"cycle": 0}], separators=(",", ":")), prefix)
        self.assertNotIn("Hidden implementation", prefix)

    def test_candidate_format_accepts_rtl_and_rejects_simulation_directives(self):
        source = candidate_source("```sv\nmodule manchester_codec; endmodule\n```")
        self.assertEqual(source, "module manchester_codec; endmodule\n")
        with self.assertRaises(ValueError):
            candidate_source("`include \"other.sv\"\nmodule manchester_codec; endmodule")
        with self.assertRaises(ValueError):
            candidate_source("module manchester_codec; /* verilator lint_off WIDTH */ endmodule")
