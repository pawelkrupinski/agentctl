"""A PASS READS A BOUNDED ANSWER (2026-12-23). The callers that run all day -- the processor's snapshot, the queue-stall probe, the
orphan pass, land's waits and refs, blame's reds and landings, the red lookups -- read the store through the laptop's tunnel,
whose one connection a whole-kind read (`items("change")`, 19.9 MB; `items("red")`, 5.1 MB) held for minutes. Each test fills a store with
hundreds of old decided items beside a few live ones, runs the caller against the REMOTE store (the wire as the laptop has it), and
holds the bytes it received under a few KB. items_where is the new call (API 5): an older store falls back to the whole kind and
answers the same."""
import json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from test_phase2 import Phase2Base  # noqa: E402

DAY = 86400
BOUND = 6000  # bytes a pass may read: the live items and the window, never the 300 decided ones (~100 KB)


class BoundedReadsTest(Phase2Base):
    def setUp(self):
        super().setUp()
        self.t = A.epoch_now()
        for i in range(300):  # decided long ago: 40 days
            self.st.put_item("change", f"old{i:04d}", "landed", {"worktree": f"/w/old{i % 7}", "head": f"h{i}", "note": "x" * 200,
                                                                 "landed_sha": f"sha{i}", "commit_keys": [{"sha": f"sha{i}"}]})
            self.st.put_item("red", f"oldred{i:04d}", "verified", {"key": f"k{i}", "note": "x" * 200})
        c = self.st.db()
        c.execute("UPDATE items SET entered_at=entered_at-?, deadline=deadline-? WHERE id LIKE 'old%'", (40 * DAY, 40 * DAY))
        c.close()
        self.st.put_item("change", "live1", "queued", {"worktree": "/w/mine", "head": "abc"})
        self.st.put_item("change", "done1", "cancelled", {"worktree": "/w/mine", "head": "abc"})
        self.st.put_item("red", "livered", "offered", {"key": "kl", "gate": True})

    def received(self, call):
        """(result, [(call name, bytes read)]) of `call()` over the remote store."""
        got = []
        real = A.open_within

        def counting(req, timeout):
            body = real(req, timeout)
            got.append((req.full_url.rsplit("/", 1)[-1], len(body)))
            return body
        A.open_within = counting
        try:
            return call(), got
        finally:
            A.open_within = real

    def bounded(self, call):
        result, got = self.received(call)
        self.assertLess(sum(n for _, n in got), BOUND, got)
        self.assertNotIn("items", [n for n, _ in got if n == "items" and _ > BOUND], got)
        return result

    def test_the_processors_snapshot_reads_only_open_items(self):
        items = self.bounded(lambda: A._snapshot_items(self.remote))
        self.assertEqual([i["id"] for i in items["change"]], ["live1"])
        self.assertEqual([i["id"] for i in items["red"]], ["livered"])

    def test_the_queue_stall_probe_reads_the_open_changes_and_the_window(self):
        ok, _why = self.bounded(lambda: A.probe_queue_moving({}, self.remote, A.epoch_now))
        self.assertTrue(ok)

    def test_the_orphan_pass_reads_one_worktrees_changes(self):
        found = self.bounded(lambda: A.worktree_change_items("/w/mine", self.remote))
        self.assertEqual([i["id"] for i in found["open"]], ["live1"])
        self.assertEqual(found["last"]["id"], "live1")  # newest id of the worktree's changes in the window

    def test_a_land_waiting_reads_the_change_of_its_head(self):
        mine = self.bounded(lambda: A.find_items(self.remote, "change", head="abc", worktree="mine"))
        self.assertEqual(sorted(i["id"] for i in mine), ["done1", "live1"])

    def test_land_status_reads_the_change_its_id_names(self):
        hits = self.bounded(lambda: A.find_items(self.remote, "change", id_part="live1"))
        self.assertEqual([i["id"] for i in hits], ["live1"])

    def test_blame_reads_the_reds_and_landings_of_its_window(self):
        dead, live = self.bounded(lambda: A.blame_records(self.remote))
        self.assertEqual((dead, live["worktrees"]), ({}, set()))
        self.assertEqual(self.bounded(lambda: A.landed_heads(self.remote)), {})

    def test_a_red_is_read_by_its_key_not_among_every_red(self):
        self.assertEqual(self.bounded(lambda: A.red_of_key(self.remote, "kl"))["id"], "livered")
        closed = self.bounded(lambda: A.red_closed_of(self.remote, "oldred0007"))
        self.assertEqual(closed["id"], "oldred0007")

    def test_an_older_store_without_items_where_answers_the_same_from_the_whole_kind(self):
        asked = dict(change=dict(head="abc", worktree="mine"), red=dict(id_part="oldred00"))
        for typ, kw in asked.items():
            new = A.find_items(self.remote, typ, **kw)
            self.api.calls = {n: c for n, c in A.served_calls().items() if n != "items_where"}
            try:
                old, got = self.received(lambda: A.find_items(self.remote, typ, **kw))
            finally:
                self.api.calls = A.served_calls()
            self.assertEqual(new, old, typ)
            self.assertIn("items", [n for n, _ in got], "the older store is asked for the kind")

    def test_a_reader_of_three_fields_receives_three_fields(self):
        full = self.received(lambda: A.find_items(self.remote, "change", ["landed"]))[1]
        cut = self.received(lambda: A.find_items(self.remote, "change", ["landed"], data_keys=("landed_sha",)))
        self.assertEqual(cut[0][0]["data"], {"landed_sha": "sha0"})
        self.assertLess(cut[1][0][1] * 5, full[0][1])

    def test_a_store_that_filters_returns_what_the_pure_filter_keeps(self):
        every = self.st.items("change")
        for kw in (dict(since=self.t - DAY), dict(worktree="old3"), dict(head="h5"), dict(id_part="old000")):
            self.assertEqual(self.st.items_where("change", None, **kw), [i for i in every if A.item_kept(i, **kw)], kw)


if __name__ == "__main__":
    unittest.main()
