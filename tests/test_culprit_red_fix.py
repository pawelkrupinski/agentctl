"""A RED'S FIX IS NO CULPRIT (blameopen.culprit_of; 2026-12-05, escalation invariant-WR.7). Tool self-tests #876 failed
on a flaky timing test right after 88e17b2fe7 landed -- blame's revert of the change that turned Main #3353 red
(`Fixes-Red: 3353`). The one commit between #875 (green) and #876 was named the culprit, and the revert fallback queued
a revert of that revert: re-applying the change that broke Main, held only by the red gate. A commit carrying
`Fixes-Red:` fixes a red; reverting it reopens that red, so the range heuristic never names one."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A, Repo, sh  # noqa: E402


class CulpritOfTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.r = Repo(self.tmp.name)
        self.green = sh(self.r.path, "git", "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def runs(self, red):
        """A red streak of one run on `red` above a green run on the base (newest first, as gh lists them)."""
        return {"runs": [{"number": 876, "status": "completed", "conclusion": "failure", "headSha": red},
                         {"number": 875, "status": "completed", "conclusion": "success", "headSha": self.green}]}

    def test_the_one_commit_of_the_range_is_the_culprit(self):
        self.r.write("x.txt", "x\n")
        c = self.r.commit("an ordinary change")
        self.assertEqual(A.culprit_of(self.r.path, self.runs(c)), c)

    def test_a_commit_fixing_a_red_is_never_the_culprit(self):
        self.r.write("x.txt", "x\n")
        c = self.r.commit("Revert change X\n\nThis reverts commit 14e4aa0d53.\n\nFixes-Red: 3353\n"
                          "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>")
        self.assertIsNone(A.culprit_of(self.r.path, self.runs(c)))


if __name__ == "__main__":
    unittest.main()
