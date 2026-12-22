import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from env.cex_slicer import slice_counterexample
from env.verifier import DEFAULT_FIXTURE, load_fixture, verify


CANDIDATES = Path(__file__).with_name("candidates")
PASSING = CANDIDATES / "pass_candidate.sv"
BROKEN = CANDIDATES / "broken_candidate.sv"


class FixtureReplayTest(unittest.TestCase):
    def test_sparse_replay_holds_levels_and_defaults_receive_at_entries(self):
        fixture = json.loads(DEFAULT_FIXTURE.read_text(encoding="utf-8"))
        fixture["cycles"] = [
            {"cycle": 0, "rst_n": 1, "rx_manch": 1, "tx_valid": 1},
            {"cycle": 3, "tx_valid": 0},
            {"cycle": 5, "rx_manch": 1, "expected_rx_valid": 0},
        ]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sparse.json"
            path.write_text(json.dumps(fixture), encoding="utf-8")
            vectors, checks = load_fixture(path)
        self.assertEqual([pins["rx_manch"] for pins in vectors], [1, 1, 1, 0, 0, 1])
        self.assertEqual([pins["tx_valid"] for pins in vectors], [1, 1, 1, 0, 0, 0])
        self.assertEqual([pins["rst_n"] for pins in vectors], [1] * 6)
        self.assertEqual(checks, {5: {"rx_valid": 0}})

    def test_synthetic_fail_fixture_describes_the_reviewed_mismatch(self):
        vectors, expected = load_fixture(DEFAULT_FIXTURE)
        other_vectors, deliberately_wrong = load_fixture(DEFAULT_FIXTURE.with_name("fail_case.json"))
        self.assertEqual(vectors, other_vectors)
        self.assertEqual([cycle for cycle in expected if expected[cycle] != deliberately_wrong[cycle]], [25, 48])

    def test_identical_failure_pattern_hashes_the_same_at_a_different_cycle(self):
        row = {"inputs": {"tx_valid": 0}, "expected": {"tx_manch": 0}, "observed": {"tx_manch": 1}}
        table, first_hash = slice_counterexample([{**row, "cycle": 3}])
        _, later_hash = slice_counterexample([{**row, "cycle": 8}])
        self.assertEqual(first_hash, later_hash)
        self.assertIn("3 | tx_valid=0 | tx_manch=0 | tx_manch=1 | tx_manch=0b1", table)


class OfflineGateTest(unittest.TestCase):
    def test_pass_candidate_completes_all_pr2_gates(self):
        result = verify(PASSING)
        self.assertEqual(result["status"], "pass", result)
        for gate in ("lint", "simulation", "coverage", "formal", "synthesis"):
            self.assertEqual(result["gates"][gate]["status"], "pass")
        self.assertEqual(result["gates"]["simulation"]["match_pct"], 100.0)
        self.assertEqual(result["gates"]["coverage"]["uncovered_bins"], [])
        self.assertEqual(result["gates"]["formal"]["prove"]["status"], "pass")
        self.assertEqual(result["gates"]["formal"]["cover"]["status"], "pass")
        self.assertGreater(result["gates"]["synthesis"]["luts"], 0)
        self.assertGreater(result["gates"]["synthesis"]["ffs"], 0)
        self.assertGreater(result["reward"], 150)
        self.assertIsNone(result["error_hash"])

    def test_broken_rtl_produces_the_same_compact_diff_on_replay(self):
        first = verify(BROKEN, sources=[PASSING])
        second = verify(BROKEN, sources=[PASSING])
        self.assertEqual(first, second)
        self.assertEqual(first["gates"]["lint"]["status"], "pass")
        self.assertEqual(first["gates"]["simulation"]["status"], "fail", first)
        self.assertEqual(first["gates"]["coverage"]["status"], "skipped")
        self.assertEqual(first["gates"]["formal"]["status"], "skipped")
        self.assertEqual(first["gates"]["synthesis"]["status"], "skipped")
        self.assertRegex(first["error_hash"], re.compile(r"^[a-f0-9]{64}$"))
        lines = first["trace_diff"].splitlines()
        self.assertEqual(lines[0], "Cycle | Inputs | Expected | Got | Diff_Bits")
        self.assertEqual([int(line.split(" | ")[0]) for line in lines[1:]], list(range(25, 30)))
        self.assertTrue(all("tx_manch=0 | tx_manch=1 | tx_manch=0b1" in line for line in lines[1:]))

    def test_syntax_failure_stops_at_gate_one(self):
        with TemporaryDirectory() as tmp:
            candidate = Path(tmp) / "invalid.sv"
            candidate.write_text("module invalid(; endmodule\n", encoding="utf-8")
            result = verify(candidate)
        lint = result["gates"]["lint"]
        self.assertEqual(lint["status"], "fail")
        self.assertTrue(lint["diagnostics"])
        self.assertEqual(result["reward"], -10 + max(-5, -0.5 * lint["error_count"]))
        self.assertEqual(result["gates"]["simulation"]["status"], "skipped")


if __name__ == "__main__":
    unittest.main()
