"""PR 3 directed regression test for reset, recovery, and first valid output."""

import unittest
from pathlib import Path

from env.verifier import verify

CANDIDATES = Path(__file__).with_name("candidates")
PASSING = CANDIDATES / "pass_candidate.sv"
RESET_FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "spec"
    / "manchester_codec"
    / "fixtures"
    / "reset_recovery.json"
)


class ResetRecoveryRegressionTest(unittest.TestCase):
    def test_reset_recovery_and_first_valid_output(self):
        """Req PR3-RESET-RECOVERY: active-low sync reset clears outputs, then first valid bit encodes 1->0."""
        result = verify(PASSING, extra_fixtures=[RESET_FIXTURE])
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["gates"]["simulation"]["status"], "pass")
        self.assertEqual(result["gates"]["simulation"]["match_pct"], 100.0)
        self.assertIsNone(result["error_hash"])


if __name__ == "__main__":
    unittest.main()