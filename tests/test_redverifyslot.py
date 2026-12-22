"""red_verify_scheduled at a missed deadline reads its workflow's runs only for a fix that has a verify file: a fix
without one has no run to look for, so the listing (a gh call) is not made."""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A, Base  # noqa: E402


class ListingRuns:
    def __init__(self):
        self.listed = []

    def main_runs(self, o_r, wfile, limit, fresh_for=0):
        self.listed.append(wfile)
        return []

    def last_listed(self, o_r, wfile, limit):
        return []


class RedVerifySlotTest(Base):
    def verify(self, fix, runs):
        item = {"id": "r1", "data": {"workflow": "nightly.yml", "fix": fix}, "deadline": 100.0}
        with mock.patch.dict(A.red_verify_scheduled.__globals__, {"red_fix_unverifiable": lambda store, it, why, t: [why]}):
            return A.red_verify_scheduled(None, item, fix, "a" * 40, "o/r", None, 200.0, runs=runs)

    def test_a_fix_without_a_verify_file_lists_no_runs(self):
        runs = ListingRuns()
        out = self.verify({"sha": "a" * 40, "next_run_at": 50.0}, runs)
        self.assertEqual([], runs.listed)
        self.assertIn("no nightly.yml run was dispatched", out[0])

    def test_a_fix_with_a_verify_file_lists_that_workflows_runs(self):
        runs = ListingRuns()
        self.verify({"sha": "a" * 40, "next_run_at": 50.0, "verify_file": "nightly.yml"}, runs)
        self.assertEqual(["nightly.yml", "nightly.yml"], runs.listed)  # the run on its way, then the runs since the slot


if __name__ == "__main__":
    unittest.main()
