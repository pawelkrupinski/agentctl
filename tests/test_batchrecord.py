"""WHAT EVERY BATCH ATTEMPT DID IS KEPT (batchrecord.py, 2026-12-15): the members and size, the check's verdict, each
bisect round, the culprit and the result on the batch item; the batch ids on each change; `analyze --type batch` lists
the attempts, failed ones included. Driven on a real store with the real check stage and bisect; only the check itself
(batch_check) and the reject's verdict writer are faked."""
import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)
from fake_clock import FakeClock  # noqa: E402
from harness import case_context  # noqa: E402
from agentctl import batchbisect, batchcheckstage, batchrecord  # noqa: E402
from agentctl.batchround import BatchRound  # noqa: E402
from agentctl.batchcheckstage import BatchCheckStage  # noqa: E402
from agentctl.batchbisect import BatchBisect  # noqa: E402
from agentctl.timelinecmd import cmd_analyze  # noqa: E402

FAIL = (False, "[error] a test failed", False)
PASS = (True, "ok", False)


class BatchRecordTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock(1000.0)
        self.d = tempfile.mkdtemp()
        self.st = A.Store(path=os.path.join(self.d, "store.db"), clock=self.clock.time)
        self.members = [{"id": n, "tip": f"tip-{n}", "worktree": f"wt-{n}"} for n in "abc"]
        self.st.put_item("batch", "movies#1", "checking",
                         {"base": "base0", "tip": "tip-c", "depth": "full", "tree": "7", "members": ["a", "b", "c"],
                          "attempts": batchrecord.attempt_began([], ["a", "b", "c"], "full", "tip-c", "base0", 1000.0)})
        self.rejected = []

    def round(self):
        ctx = case_context()
        return BatchRound("REPO", "movies#1", self.clock, self.st, self.d, "TREE", self.st.item("batch", "movies#1"),
                          self.members, machine=ctx.machine, ci_runs=ctx.runs, leases=ctx.leases)

    def check_fails_and_bisects_to_b(self):
        """Whole batch fails; the bisect: first 2 members fail, first 1 passes, first 2 fail again (the culprit confirmed)."""
        answers = iter([FAIL, FAIL, PASS, FAIL])

        def check(*args, **kw):
            self.clock.advance(60)
            return next(answers)

        def verdict(st, d, e, status, text, tail, **fields):
            self.rejected.append((e["id"], status, fields))

        r = self.round()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(batchcheckstage, "batch_check", check))
            stack.enter_context(mock.patch.object(batchbisect, "batch_check", check))
            stack.enter_context(mock.patch.object(batchbisect, "queue_verdict", verdict))
            stack.enter_context(mock.patch.object(batchbisect, "culprit_own_failure", lambda *a, **k: True))
            self.assertIsNone(BatchCheckStage(r, inbox=case_context().inbox).check())
            BatchBisect(r, inbox=case_context().inbox).bisect_failed()

    def test_a_failed_and_bisected_batch_records_its_members_and_rounds(self):
        self.check_fails_and_bisects_to_b()
        a = self.st.item("batch", "movies#1")["data"]["attempts"][0]
        self.assertEqual((a["members"], a["size"], a["started"], a["check"]), (["a", "b", "c"], 3, 1000.0, "failed"))
        self.assertEqual([(x["members"], x["verdict"], x["end"] - x["start"]) for x in a["rounds"]],
                         [(2, "fail", 60.0), (1, "pass", 60.0), (2, "fail", 60.0)])
        self.assertEqual((a["culprits"], a["culprit_verdict"], a["result"], a["prefix"]), (["b"], "rejected", "prefix-pushing", ["a"]))
        self.assertGreaterEqual(a["ended"], a["rounds"][-1]["end"])

    def test_a_rejected_change_names_the_batch_that_rejected_it(self):
        self.check_fails_and_bisects_to_b()
        self.assertEqual([(i, s, f["rejected_by"]) for i, s, f in self.rejected], [("b", "rejected", "movies#1")])

    def test_a_pushed_batch_records_its_sha_and_every_change_the_batches_it_was_in(self):
        self.assertEqual(batchrecord.batch_ids_with({"batch_ids": ["movies#1"]}, "movies#2"), ["movies#1", "movies#2"])
        self.assertEqual(batchrecord.batch_ids_with({"batch_ids": ["movies#2"]}, "movies#2"), ["movies#2"])
        self.assertTrue(batchrecord.record_attempts(self.st, "movies#1", lambda a: batchrecord.attempt_ended(a, "pushed", 1500.0, pushed_sha="f" * 40)))
        a = self.st.item("batch", "movies#1")["data"]["attempts"][0]
        self.assertEqual((a["result"], a["pushed_sha"], a["ended"]), ("pushed", "f" * 40, 1500.0))

    def test_analyze_type_batch_lists_the_failed_batch_with_its_size_and_rounds(self):
        self.check_fails_and_bisects_to_b()
        args = argparse.Namespace(type="batch", since=0, tsv=False, json=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_analyze(args, self.st, self.clock.time), 0)
        rows = json.loads(out.getvalue())["attempts"]
        self.assertEqual([(r["batch"], r["size"], r["check"], len(r["rounds"]), r["culprits"], r["result"]) for r in rows],
                         [("movies#1", 3, "failed", 3, ["b"], "prefix-pushing")])
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            cmd_analyze(argparse.Namespace(type="batch", since=0, tsv=False, json=False), self.st, self.clock.time)
        self.assertIn("movies#1.1 size 3 full: check failed, 3 bisect round(s), culprit b rejected, prefix-pushing", text.getvalue())


if __name__ == "__main__":
    unittest.main()
