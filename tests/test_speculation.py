"""THE SPECULATIVE VERIFICATION (speculation.py, the owner 2026-12-12): a checked change held behind a checking batch is
verified on the batch's tip, and that verdict counts only when main is exactly that tip and the change's commits are
the ones verified. The pure decisions, the tick's start and reap step, and the executor writing only its own record;
the whole queue's behaviour over real days is tests/test_queue_sim.py SpeculativeVerificationTest."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402

TIP, OLD, OTHER = "t" * 40, "o" * 40, "x" * 40


def batch(state="checking", tip=TIP, members=("m1",), depth="fast"):
    return {"id": "q#7", "state": state, "data": {"tip": tip, "base": OLD, "members": list(members), "depth": depth}}


def change(**kw):
    return {"id": "c1", "seq": 3, "status": "checked", "head": "h" * 40, "tip": "p" * 40, "checked_base": OLD,
            "checked_where": "on ci-runner", **kw}


class WantedTest(unittest.TestCase):
    def test_a_change_held_behind_a_checking_batch_is_speculated_on_its_tip(self):
        self.assertTrue(A.speculation_wanted(change(), None, batch(), 0, False))

    def test_never_for_a_red_fix_a_member_a_batch_not_checking_or_a_red_pre_check(self):
        self.assertFalse(A.speculation_wanted(change(), None, batch(), 0, True))
        self.assertFalse(A.speculation_wanted(change(id="m1"), None, batch(), 0, False))
        for state in ("assembling", "bisecting", "pushing"):
            self.assertFalse(A.speculation_wanted(change(), None, batch(state=state), 0, False), state)
        self.assertFalse(A.speculation_wanted(change(), None, batch(depth="red"), 0, False))
        self.assertFalse(A.speculation_wanted(change(status="queued"), None, batch(), 0, False))

    def test_one_per_change_and_tip_and_the_in_flight_cap(self):
        self.assertFalse(A.speculation_wanted(change(), {"base": TIP, "state": "failed"}, batch(), 0, False))
        self.assertTrue(A.speculation_wanted(change(), {"base": OTHER, "state": "passed"}, batch(), 0, False))
        self.assertFalse(A.speculation_wanted(change(), {"base": OTHER, "state": "running"}, batch(), 0, False))
        self.assertFalse(A.speculation_wanted(change(), None, batch(), A.SPECULATIONS_IN_FLIGHT, False))


class StandingTest(unittest.TestCase):
    def spec(self, **kw):
        return {**A.speculation_started(change(), batch(), 100.0), "state": "passed", "tip": "v" * 40, **kw}

    def test_a_passed_speculation_is_adopted_only_on_exactly_its_base(self):
        self.assertEqual(A.speculation_standing(change(), self.spec(), TIP, False), "adopt")
        self.assertEqual(A.speculation_standing(change(), self.spec(), OTHER, False), "none")  # the batch did not land as it was

    def test_never_for_other_commits_than_the_ones_verified(self):
        self.assertEqual(A.speculation_standing(change(head="z" * 40), self.spec(), TIP, False), "none")

    def test_a_failed_or_void_one_stands_for_nothing_and_a_running_one_is_waited_for_only_while_alive(self):
        for state in ("failed", "void"):
            self.assertEqual(A.speculation_standing(change(), self.spec(state=state), TIP, True), "none", state)
        self.assertEqual(A.speculation_standing(change(), self.spec(state="running"), TIP, True), "wait")
        self.assertEqual(A.speculation_standing(change(), self.spec(state="running"), TIP, False), "none")
        self.assertEqual(A.speculation_standing(change(), None, TIP, True), "none")

    def test_adopted_it_reads_as_a_verify_round_on_main_its_full_check_kept(self):
        got = A.speculation_adopted(change(full_base="f" * 40, full_tip="g" * 40), self.spec(areas=["web"]), A.VERIFY_MODE)
        self.assertEqual((got["checked_base"], got["tip"], got["checked_mode"], got["full_base"], got["full_tip"],
                          got["verified_areas"]), (TIP, "v" * 40, A.VERIFY_MODE, "f" * 40, "g" * 40, ["web"]))
        first = A.speculation_adopted(change(), self.spec(), A.VERIFY_MODE)  # checked fully once: that check is the full one
        self.assertEqual((first["full_base"], first["full_tip"]), (OLD, "p" * 40))
        self.assertIn("verified speculatively on batch q#7", first["checked_where"])


class TickTest(unittest.TestCase):
    """speculationtick.tick_speculations over a real store: started while a tree is free, capped, a dead round reaped."""

    def setUp(self):
        self.st = A.Store(path=os.path.join(tempfile.mkdtemp(), "store.db"), clock=lambda: 1000.0)
        for eid in ("c1", "c2"):
            self.st.put_item("change", eid, "checked", {})
        self.spawned = []

    def tick(self, t, todo, held_by=batch(), free=True):
        saved = (A.speculationtick.batch_goes_first, A.speculationtick.check_tree_slot_free, A.speculationtick.checker_alive)
        A.speculationtick.batch_goes_first = lambda st, d: held_by
        A.speculationtick.check_tree_slot_free = lambda st, repo, d: free
        A.speculationtick.checker_alive = lambda st, eid: None
        try:
            return A.tick_speculations("repo", tempfile.mkdtemp(), self.st, t, todo, {},
                                       spawn=lambda repo, d, eid: self.spawned.append(eid))
        finally:
            (A.speculationtick.batch_goes_first, A.speculationtick.check_tree_slot_free,
             A.speculationtick.checker_alive) = saved

    def spec(self, eid):
        return A.speculation_of(self.st.item("change", eid))

    def test_the_oldest_held_change_is_started_up_to_the_cap_and_nothing_while_no_tree_is_free(self):
        todo = [change(id="c2", seq=5), change(id="c1", seq=4)]
        self.assertEqual(self.tick(1000.0, todo, free=False), [])
        self.assertEqual(self.spawned, [])
        self.tick(1000.0, todo)
        self.assertEqual(self.spawned, ["c1"][:A.SPECULATIONS_IN_FLIGHT])
        self.assertEqual((self.spec("c1")["state"], self.spec("c1")["base"], self.spec("c1")["batch"]), ("running", TIP, "q#7"))

    def test_nothing_without_a_checking_batch_holding_it(self):
        self.tick(1000.0, [change()], held_by=None)
        self.tick(1000.0, [change()], held_by=batch(state="pushing"))
        self.assertEqual(self.spawned, [])

    def test_a_round_whose_executor_died_is_reaped_after_its_grace_and_frees_the_cap(self):
        self.tick(1000.0, [change()])
        self.tick(1000.0 + A.SPECULATION_START_GRACE - 1, [change()])
        self.assertEqual(self.spec("c1")["state"], "running")
        self.tick(1000.0 + A.SPECULATION_START_GRACE, [change()], held_by=batch(tip=OTHER))
        self.assertEqual(self.spec("c1")["state"], "running", "reaped, then started again on the new tip")
        self.assertEqual(self.spec("c1")["base"], OTHER)
        self.assertEqual(self.spawned, ["c1", "c1"])


class ExecutorRecordTest(unittest.TestCase):
    """speculationround: the round's copy is never the change's own record, and an older round never overwrites a newer."""

    def test_the_round_works_on_a_stateless_copy_under_its_own_id(self):
        e = change(seq=9, commits=["a"], remote={"run": 5}, remote_run=5)
        shadow = A.speculative_copy(e)
        self.assertEqual((shadow["id"], shadow["status"], shadow["seq"], "remote" in shadow, "remote_run" in shadow),
                         ("c1-speculative", None, None, False, False))
        shadow["commits"].append("b")
        self.assertEqual(e["commits"], ["a"], "a deep copy: the change's own commits untouched")

    def test_a_verdict_is_merged_only_into_its_own_round_s_record(self):
        st = A.Store(path=os.path.join(tempfile.mkdtemp(), "store.db"), clock=lambda: 1000.0)
        st.put_item("change", "c1", "checked", {"record": {"id": "c1"}})
        old = A.speculation_started(change(), batch(), 100.0)
        new = A.speculation_started(change(), batch(tip=OTHER), 200.0)
        st.merge_item("change", "c1", {A.SPECULATION_KEY: new})
        A.record_speculation(st, "c1", old, {"state": "passed", "tip": "v" * 40})
        self.assertEqual(A.speculation_of(st.item("change", "c1"))["state"], "running")
        A.record_speculation(st, "c1", new, {"state": "failed"})
        self.assertEqual(A.speculation_of(st.item("change", "c1"))["state"], "failed")
        self.assertEqual(st.item("change", "c1")["data"]["record"], {"id": "c1"}, "the change's record untouched")


if __name__ == "__main__":
    unittest.main()
