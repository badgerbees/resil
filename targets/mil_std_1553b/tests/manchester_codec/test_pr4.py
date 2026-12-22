"""A sampling bug that idealized simulation misses must fail formal equivalence."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from env.verifier import verify


class FormalRegressionTest(unittest.TestCase):
    def test_formal_catches_one_cycle_rx_sample_shift(self):
        original = Path(__file__).with_name("candidates") / "pass_candidate.sv"
        source = original.read_text(encoding="utf-8")
        marker = "rx_left == 6'd37"
        self.assertEqual(source.count(marker), 1)
        with TemporaryDirectory() as tmp:
            shifted = Path(tmp) / original.name
            shifted.write_text(source.replace(marker, "rx_left == 6'd36"), encoding="utf-8")
            result = verify(shifted)
        self.assertEqual(result["gates"]["simulation"]["match_pct"], 100)
        self.assertEqual(result["gates"]["formal"]["prove"]["status"], "fail", result)
        self.assertEqual(result["gates"]["synthesis"]["status"], "skipped")
        self.assertIsNotNone(result["trace_diff"], result)
        self.assertRegex(result["error_hash"], r"^[0-9a-f]{64}$")
        self.assertLessEqual(len(result["trace_diff"].splitlines()), 6)
