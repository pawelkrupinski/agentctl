"""The decisions split off their effects (CLAUDE.md, "Compute, then commit"): each a pure function over values already
read, tested here with plain values -- no store, no clock, no files."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


def hold(iid, deadline):
    return {"id": iid, "deadline": deadline, "data": {"by": "me"}}


class HoldsAtTest(unittest.TestCase):
    def test_the_live_hold_is_the_one_lasting_longest_and_the_due_ones_are_past_their_deadline(self):
        live, due = A.holds_at([hold("a", 50), hold("b", 200), hold("c", 150), hold("d", 100)], 100, True)
        self.assertEqual(live["id"], "b")
        self.assertEqual([h["id"] for h in due], ["a", "d"])

    def test_of_two_lasting_as_long_the_first_is_live(self):
        live, _due = A.holds_at([hold("a", 200), hold("b", 200)], 100, True)
        self.assertEqual(live["id"], "a")

    def test_a_reader_that_only_reads_expires_nothing(self):
        live, due = A.holds_at([hold("a", 50)], 100, False)
        self.assertIsNone(live)
        self.assertEqual(due, [])


class TickSnapshotTest(unittest.TestCase):
    def test_the_snapshot_briefs_the_items_and_splits_the_queue_into_waiting_and_queued(self):
        item = {"id": "c1", "state": "queued", "deadline": 9.0, "level": 0, "data": {"worktree": "/w/one"}}
        items = {"change": [item], "batch": [], "red": [], "condition": [], "revert": []}
        rows = [{"worktree": "/w/one", "state": "queued"}, {"worktree": "/w/two", "state": "waiting"}]
        snap = A.tick_snapshot(rows, items, ["ask"], hold("land#1", 300.0), 100.0, "v1", "rev", {})
        self.assertEqual((snap["tick_at"], snap["version"], snap["rev"]), (100.0, "v1", "rev"))
        self.assertEqual(snap["changes"], [{"id": "c1", "state": "queued", "deadline": 9.0, "level": 0,
                                            "worktree": "/w/one"}])
        self.assertEqual((snap["waiting"], snap["queued"]), (["/w/two"], ["/w/one"]))
        self.assertEqual(snap["hold"], {"id": "land#1", "until": 300.0, "by": "me", "why": None})
        self.assertEqual(snap["asks"], ["ask"])


class AwakeSinceTest(unittest.TestCase):
    def test_a_gap_past_the_sleep_gap_starts_the_awake_clock_now(self):
        self.assertEqual(A.awake_since({"awake_since": 5.0}, 1000.0, A.knob_watchdog_sleep_gap() + 1), 1000.0)

    def test_a_short_gap_or_none_keeps_the_last_wake(self):
        self.assertEqual(A.awake_since({"awake_since": 5.0}, 1000.0, 1.0), 5.0)
        self.assertEqual(A.awake_since({}, 1000.0, None), 0.0)


class RetryHoldWordsTest(unittest.TestCase):
    REGEN = {"regen_hold": {"files": ["a.tsv"], "cmd": "regen"}, "worktree": "/w/x", "retry_after": 0}

    def test_a_regen_hold_names_its_worktree_gone_only_on_the_laptop(self):
        self.assertIn("its worktree /w/x is gone", A.retry_hold_words(self.REGEN, False, "sync")[1])
        self.assertNotIn("is gone", A.retry_hold_words(self.REGEN, False, "server")[1])
        self.assertNotIn("is gone", A.retry_hold_words(self.REGEN, True, "sync")[1])

    def test_an_infra_retry_says_its_why(self):
        kind, why = A.retry_hold_words({"why": "infra: network", "retry_after": 0}, False, "sync")
        self.assertEqual(kind, "retry")
        self.assertIn("an infra failure: network", why)


class BatchStatusLineTest(unittest.TestCase):
    def test_the_deadline_counts_from_the_time_given(self):
        bt = {"id": "b1", "state": "checking", "deadline": 700.0, "data": {}}
        self.assertEqual(A.batch_status_line(bt, 100.0), "batch b1: checking, deadline in 10 min")


class WorktreeReadsDueTest(unittest.TestCase):
    def test_the_commits_are_read_again_only_when_head_moved_or_is_unknown(self):
        c = {"head": "abc", "commits": [], "dirty_at": 1000.0}
        self.assertEqual(A.worktree_reads_due(c, "abc", 1001.0), (False, False))
        self.assertEqual(A.worktree_reads_due(c, "def", 1001.0)[0], True)
        self.assertEqual(A.worktree_reads_due(c, None, 1001.0)[0], True)
        self.assertEqual(A.worktree_reads_due({"head": "abc"}, "abc", 1001.0)[0], True)

    def test_the_dirty_files_are_read_again_once_their_ttl_passed(self):
        c = {"head": "abc", "commits": [], "dirty_at": 1000.0}
        self.assertTrue(A.worktree_reads_due(c, "abc", 1000.0 + A.STATUS_DIRTY_TTL)[1])

    def test_the_dirty_lines_are_the_first_twenty_non_empty_ones(self):
        self.assertEqual(A.dirty_lines("".join(f" M f{i}\n\n" for i in range(30))), [f" M f{i}" for i in range(20)])


class ExplorerDueTest(unittest.TestCase):
    def test_the_explorer_looks_again_once_explorer_every_passed_since_its_last_look(self):
        self.assertTrue(A.explorer_due(None, A.EXPLORER_EVERY))
        self.assertFalse(A.explorer_due(100.0, 100.0 + A.EXPLORER_EVERY - 1))
        self.assertTrue(A.explorer_due("100", 100.0 + A.EXPLORER_EVERY))


class LocalTimeTest(unittest.TestCase):
    def test_the_local_formats_read_the_zone_the_process_runs_in(self):
        import time
        t = 86400 * 3 + 3600 + 120
        self.assertEqual(A.local_hhmm(t), time.strftime("%H:%M", time.localtime(t)))
        self.assertEqual(A.local_day_hhmm(str(t)), time.strftime("%Y-%m-%d %H:%M", time.localtime(t)))


if __name__ == "__main__":
    unittest.main()
