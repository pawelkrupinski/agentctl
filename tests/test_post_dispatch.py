"""post_dispatch (workflowdispatch.py): each dispatch has its own owner record, and a record that fails to write after a
sent POST never turns the sent dispatch into "could not dispatch" (the review of 2026-12-07: the key was the second, so
two dispatches of one second with different inputs overwrote each other; a failed record after the POST was reported as
a refusal, and the next caller dispatched it again)."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class PostDispatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        saved_env = os.environ.get("AGENTCTL_DISPATCH_DIR")
        os.environ["AGENTCTL_DISPATCH_DIR"] = os.path.join(os.path.realpath(tmp.name), "dispatches")
        self.addCleanup(lambda: os.environ.pop("AGENTCTL_DISPATCH_DIR", None) if saved_env is None
                        else os.environ.__setitem__("AGENTCTL_DISPATCH_DIR", saved_env))
        self.posts: list[dict] = []
        saved = {n: getattr(A, n) for n in ("api", "epoch_now")}
        A.api = lambda o_r, method, path, body=None, **kw: self.posts.append(body)
        A.epoch_now = lambda: 1_000_000.5
        self.addCleanup(lambda: [setattr(A, n, v) for n, v in saved.items()])

    def send(self, inputs, sha="a" * 40):
        return A.post_dispatch("o/r", ".github/workflows/w.yml", "W", inputs, sha=sha, purpose="p", agent="red verify")

    def test_two_dispatches_of_one_second_with_different_inputs_keep_both_records(self):
        self.assertIsNone(self.send({"recording": "1"}))
        self.assertIsNone(self.send({"recording": "2"}))
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(sorted(r["inputs"]["recording"] for r in A.dispatch_records()), ["1", "2"])

    def test_a_record_that_fails_after_the_post_is_retried_and_the_dispatch_stays_sent(self):
        real, attempts = A.record_dispatch, []

        def flaky(**kw):
            attempts.append(kw["key"])
            if len(attempts) == 1:
                raise OSError("disk full")
            return real(**kw)

        A.record_dispatch = flaky
        self.addCleanup(setattr, A, "record_dispatch", real)
        self.assertIsNone(self.send({"recording": "1"}))
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(len(A.dispatch_records()), 1)

    def test_a_record_that_keeps_failing_still_reports_the_dispatch_as_sent(self):
        real = A.record_dispatch

        def broken(**kw):
            raise OSError("disk full")

        A.record_dispatch = broken
        self.addCleanup(setattr, A, "record_dispatch", real)
        self.assertIsNone(self.send({"recording": "1"}))
        self.assertEqual(len(self.posts), 1)

    def test_a_refused_post_is_still_the_refusal_text(self):
        def refuse(*a, **kw):
            raise RuntimeError("HTTP 400")

        A.api = refuse
        self.assertIn("HTTP 400", self.send({}) or "")
        self.assertEqual(A.dispatch_records(), [])


if __name__ == "__main__":
    unittest.main()
