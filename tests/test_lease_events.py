"""A RED'S LEASE LEAVES AN AUDIT TRAIL (2026-12-04: nobody could read WHEN a red's lease was taken -- the server store kept
no events for that red). A `red/<key>` lease taken, renewed, released or lapsed writes an event on item (red, <key>) in
the store's own events table, beside the red's other events, naming the session; `red history <key>` prints them."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class LeaseEventsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.t = [1_000_020.0]
        self.st = A.Store(path=os.path.join(self.root, "store.db"), clock=lambda: self.t[0])

    def kinds(self, key="k1"):
        return [e["kind"] for e in self.st.item_events("red", key) if e["kind"].startswith("lease.")]

    def test_take_renew_and_release_are_events_of_the_red_naming_the_session(self):
        got = self.st.acquire("red/k1", "laptop:fixer:7", 60, 600, progress="a", meta={"session": "sess-1"})
        self.t[0] += 120
        self.assertEqual(self.st.renew("red/k1", got["epoch"], got["secret"], "b", 60), "lost")  # lapsed before the beat
        again = self.st.acquire("red/k1", "laptop:fixer:8", 60, 600, progress="a", meta={"session": "sess-2"})
        self.t[0] += 10
        self.assertEqual(self.st.renew("red/k1", again["epoch"], again["secret"], "b", 60), "ok")
        self.st.release("red/k1", again["epoch"], again["secret"], outcome="done")
        self.assertEqual(self.kinds(), ["lease.taken", "lease.lapsed", "lease.taken", "lease.renewed", "lease.released"])
        taken = [e for e in self.st.item_events("red", "k1") if e["kind"] == "lease.taken"]
        self.assertEqual([e["refs"]["session"] for e in taken], ["sess-1", "sess-2"])
        self.assertEqual([e["refs"]["epoch"] for e in taken], [1, 2])
        self.assertEqual(taken[0]["at"], 1_000_020.0)

    def test_a_lease_taken_over_after_it_expired_records_the_lapse_of_the_earlier_holder(self):
        self.st.acquire("red/k1", "laptop:fixer:7", 60, 600, meta={"session": "sess-1"})
        self.t[0] += 100
        self.st.acquire("red/k1", "ci:fixer:9", 60, 600, meta={"session": "sess-2"})
        lapsed = [e for e in self.st.item_events("red", "k1") if e["kind"] == "lease.lapsed"]
        self.assertEqual([(e["refs"]["session"], e["refs"]["holder"]) for e in lapsed], [("sess-1", "laptop:fixer:7")])

    def test_a_lease_that_is_no_reds_writes_no_red_event(self):
        got = self.st.acquire("check/abc", "laptop:check:1", 60, 600)
        self.st.release("check/abc", got["epoch"], got["secret"])
        self.assertEqual([e for e in self.st.events() if e["item_type"] == "red"], [])

    def test_renewals_are_written_at_most_once_a_minute(self):
        got = self.st.acquire("red/k1", "laptop:fixer:7", 600, 6000, progress="p0")
        for i in range(1, 6):
            self.t[0] += 5
            self.st.renew("red/k1", got["epoch"], got["secret"], f"p{i}", 600)
        self.assertEqual(self.kinds().count("lease.renewed"), 1)

    def test_red_history_prints_the_lease_events_in_order(self):
        got = self.st.acquire("red/k1", "laptop:fixer:7", 60, 600, meta={"session": "sess-1"})
        self.t[0] += 5
        self.st.release("red/k1", got["epoch"], got["secret"], outcome="done")
        text = A.red_trail_text(self.st, "k1")
        self.assertLess(text.index("lease.taken"), text.index("lease.released"))
        self.assertIn("sess-1", text)
        self.assertIn("no events", A.red_trail_text(self.st, "nope"))


if __name__ == "__main__":
    unittest.main()
