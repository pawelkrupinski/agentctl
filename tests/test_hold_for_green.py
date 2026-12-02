"""CHECKED, HOLDING FOR GREEN (lib/agentctl/holdforgreen.py; the owner, 2026-12-02): a production change checked while the
gate is red holds for green -- its deadline kept while only the gate holds it, its state read as what it is. The queue
scenarios (red -> holding -> green -> one push; main moving; the fix landing; a failing re-check) are the simulator's:
tests/test_queue_sim.py HoldForGreenTest."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402

H = 3600


def waiting_item(iid, deadline, held=None, state="waiting", version=1):
    return {"id": iid, "state": state, "version": version, "deadline": deadline,
            "data": {"held_for_green": held} if held is not None else {}}


class HoldingLapsTest(unittest.TestCase):
    """The decision (pure): which holding changes' deadlines restart, and why."""

    def test_red_marks_a_new_holding_change_and_restarts_its_deadline(self):
        [lap] = A.holding_laps([waiting_item("a", 1000 + 6 * H)], True, 1000.0)
        self.assertEqual((lap.it["id"], lap.held), ("a", 1000.0))
        self.assertIn("checked, holding for green", lap.text)

    def test_red_leaves_a_marked_change_far_from_its_deadline_alone(self):
        self.assertEqual(A.holding_laps([waiting_item("a", 1000 + 2 * H, held=500.0)], True, 1000.0), [])

    def test_red_restarts_a_marked_change_near_its_deadline_and_keeps_when_it_began(self):
        [lap] = A.holding_laps([waiting_item("a", 1000 + A.HOLD_LAP_MARGIN - 1, held=500.0)], True, 1000.0)
        self.assertEqual(lap.held, 500.0)

    def test_red_restarts_one_already_past_its_deadline(self):
        [lap] = A.holding_laps([waiting_item("a", 900, held=500.0)], True, 1000.0)
        self.assertEqual(lap.held, 500.0)

    def test_green_restarts_a_marked_change_once_and_clears_the_mark(self):
        [lap] = A.holding_laps([waiting_item("a", 1000 + 10, held=500.0)], False, 1000.0)
        self.assertIsNone(lap.held)
        self.assertIn("counts from now", lap.text)

    def test_green_leaves_an_unmarked_change_and_other_states_alone(self):
        self.assertEqual(A.holding_laps([waiting_item("a", 1000), waiting_item("b", 900, held=5.0, state="checked")],
                                        False, 1000.0), [])
        self.assertEqual(A.holding_laps([waiting_item("b", 900, state="queued")], True, 1000.0), [])


class LapHoldingChangesTest(unittest.TestCase):
    """The orchestrator over a real store: a quiet self-move of the `waiting` item, its deadline restarted."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hfg-")
        self.now = [1_800_000_000.0]
        self.st = A.Store(os.path.join(self.tmp, "store.db"), clock=lambda: self.now[0])

    def test_a_red_longer_than_the_state_deadline_never_leaves_it_past_its_deadline(self):
        self.st.put_item("change", "a", "waiting", {"worktree": "/w/a"})
        for _ in range(int(10 * H / 60)):  # ten hours of ticks, red throughout
            A.lap_holding_changes(self.st, True, self.now[0])
            self.assertGreater(self.st.item("change", "a")["deadline"], self.now[0])
            self.now[0] += 60
        it = self.st.item("change", "a")
        self.assertEqual((it["state"], it["data"]["held_for_green"]), ("waiting", 1_800_000_000.0))
        self.assertEqual(it["entered_at"], 1_800_000_000.0, "a self-move: its time in the state is kept")

    def test_at_green_its_deadline_counts_from_the_green(self):
        self.st.put_item("change", "a", "waiting", {"worktree": "/w/a"})
        A.lap_holding_changes(self.st, True, self.now[0])
        self.now[0] += 5 * H
        self.assertEqual(len(A.lap_holding_changes(self.st, False, self.now[0])), 1)
        it = self.st.item("change", "a")
        self.assertEqual(it["deadline"], self.now[0] + A.machine_state("change", "waiting").deadline)
        self.assertIsNone(it["data"]["held_for_green"])
        self.assertEqual(A.lap_holding_changes(self.st, False, self.now[0] + 60), [], "once")

    def test_the_lap_is_quiet(self):
        self.st.put_item("change", "a", "waiting", {"worktree": "/w/a"})
        A.lap_holding_changes(self.st, True, self.now[0])
        ev = self.st.item_events("change", "a")[-1]
        self.assertEqual(ev.get("severity"), "info")
        self.assertFalse(ev.get("audience"))


class HoldingLabelTest(unittest.TestCase):
    def test_land_status_says_checked_holding_for_green(self):
        r = {"id": "c1", "state": "waiting", "worktree": "/w/a", "head": "abc", "deadline": 1000 + 600}
        line = A.land_status_line(r, None, set(), 1000)
        self.assertIn("  c1  checked, holding for green  /w/a", line)
        self.assertIn("  c1  queued  /w/a", A.land_status_line({**r, "state": "queued"}, None, set(), 1000))


if __name__ == "__main__":
    unittest.main()
