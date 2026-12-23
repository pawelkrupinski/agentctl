"""A CHECKED CHANGE'S PLAN READ that fails for the ENVIRONMENT (2026-12-04: `python3: not found` on ci-runner turned 48 full
rounds and 53 verify rounds of passed changes into re-checks, silently): queuerebase.ChangeRebase holds the change `checked`
(returns busy, no round, no state move), reads again after PLAN_FAULT_DELAY, and writes ONE inbox notice at the second
failure; a plan the hook answered garbage to is still the old full round."""
import contextlib
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)
from agentctl import queuerebase  # noqa: E402
from agentctl import batchplanfault  # noqa: E402
from agentctl.batchplanfault import PLAN_FAULT_DELAY, ChangePlanHold  # noqa: E402
from agentctl.queue import HookRead  # noqa: E402
from agentctl.queuerebase import ChangeRebase  # noqa: E402


class Clock:
    def __init__(self, now):
        self.now = now

    def time(self):
        return self.now


class Inbox:
    def __init__(self):
        self.lines = []

    def write(self, command, verdict, verdicts, tail, exit_code, *a, **k):
        self.lines.append(verdict)

    def ack(self, ids):
        pass

    def opening(self):
        return contextlib.nullcontext()


def rebase(entry, clock, inbox):
    return ChangeRebase("repo", "d", entry, "tree", clock, object(), plan=ChangePlanHold("d", object(), entry, clock, inbox))


class ChangePlanFault(unittest.TestCase):

    def test_the_push_composes_its_rebase_with_the_plan_hold_from_the_module_that_owns_the_hold(self):
        """queuediff gets the rebase WITH its plan hold from batchplanfault (its fan-out fell from 10 to 9: it no longer builds
        the hold beside the rebase)."""
        entry, clock, inbox = {"id": "e1", "checked_base": "b" * 40, "tip": "t" * 40}, Clock(0), Inbox()
        made = batchplanfault.change_rebase("repo", "d", entry, "tree", clock, object(), inbox=inbox)
        self.assertIsInstance(made, ChangeRebase)
        self.assertIsInstance(made.plan, ChangePlanHold)
        self.assertEqual((made.plan.d, made.plan.e, made.plan.inbox), ("d", entry, inbox))

    def setUp(self):
        self.entry = {"id": "c1", "checked_base": "b" * 40, "tip": "t" * 40, "checked_mode": queuerebase.VERIFY_MODE}
        self.inbox, self.saved, self.logs = Inbox(), [], []
        self.patches = [
            mock.patch.object(queuerebase, "wlog", lambda d, text, now: None),
            mock.patch.object(batchplanfault, "wlog", lambda d, text, now: self.logs.append(text)),
            mock.patch.object(batchplanfault.ChangeRecords, "__init__", lambda s, st, d: None),
            mock.patch.object(batchplanfault.ChangeRecords, "save", lambda s, e: self.saved.append(dict(e))),
            mock.patch.object(queuerebase, "range_paths", return_value=["a"]),
            mock.patch.object(queuerebase, "precheck_hook", return_value="HOOK"),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def onto(self, now, read):
        r = rebase(self.entry, Clock(now), self.inbox)
        with mock.patch.object(batchplanfault, "hook_read", return_value=read):
            return r.onto("b" * 40)

    def test_a_plan_unreadable_for_the_environment_holds_the_change_and_notices_once(self):
        fault = HookRead(None, "exit 127: python3: not found")
        self.assertEqual(self.onto(1000.0, fault), "busy")
        self.assertEqual(self.entry["plan_fault"]["n"], 1)
        self.assertEqual(self.inbox.lines, [], "the first failure is retried, not noticed")
        self.assertEqual(self.onto(1000.0 + PLAN_FAULT_DELAY / 2, fault), "busy", "inside the delay: not read again")
        self.assertEqual(self.entry["plan_fault"]["n"], 1)
        self.assertEqual(self.onto(1000.0 + PLAN_FAULT_DELAY + 1, fault), "busy")
        self.assertEqual(len(self.inbox.lines), 1, "the second failure writes ONE notice")
        self.assertIn("python3: not found", self.inbox.lines[0])
        self.assertEqual(self.onto(1000.0 + 2 * PLAN_FAULT_DELAY + 2, fault), "busy")
        self.assertEqual(len(self.inbox.lines), 1, "and no more")
        self.assertNotIn("status", self.entry, "never moved to queued: no round, no re-check")

    def test_a_garbage_plan_is_still_a_full_round(self):
        moved = mock.Mock()
        r = rebase(self.entry, Clock(5.0), self.inbox)
        with mock.patch.object(batchplanfault, "hook_read", return_value=HookRead(None)), \
                mock.patch.object(queuerebase, "set_change", moved):
            self.assertEqual(r.onto("b" * 40), "queued")
        self.assertEqual(moved.call_args.args[2:4], (self.entry, "queued"))
        self.assertEqual(self.inbox.lines, [])


if __name__ == "__main__":
    unittest.main()
