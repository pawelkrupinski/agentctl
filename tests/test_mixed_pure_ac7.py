"""The pure decisions split out of mixed functions (ac-mixed-7, 2026-12-23): each runs on plain values, no fake."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class RevertsPureTest(unittest.TestCase):
    def test_parse_revert_log_reads_records_oldest_first_and_skips_short_ones(self):
        rec = lambda sha, body, rv="", rw="", rl="": f"\x1e{sha}\x1fsubject {sha}\x1f{body}\x1f{rv}\x1f{rw}\x1f{rl}"
        out = A.parse_revert_log(rec("aaa", "This reverts commit abcdef1234567.\n") + rec("bbb", "plain", rw="deadbeef1") + "\x1ecut\x1fshort")
        self.assertEqual([c["sha"] for c in out], ["bbb", "aaa"])
        self.assertEqual(out[1]["reverts"], ["abcdef1234567"])
        self.assertEqual(out[0]["reverts"], [])
        self.assertEqual(A.parse_revert_log(""), [])

    def test_is_revert_message_sees_gits_line_only_at_a_line_start(self):
        self.assertTrue(A.is_revert_message("Revert x\n\nThis reverts commit abcdef1."))
        self.assertFalse(A.is_revert_message("mentions This reverts commit abcdef1 mid-line"))
        self.assertFalse(A.is_revert_message(None))

    def test_group_landings_groups_by_change_and_skips_unresolved_commits(self):
        recs = {"k1": {"change": "c1"}, "k2": {"change": "c1"}, "k3": {"change": "c2"}}
        orig = A.lander_of_commit
        A.lander_of_commit = lambda idx, key: recs.get(key["id"])
        try:
            got = A.group_landings({}, [("s1", {"id": "k1", "subject": "one"}), None, ("s2", {"id": "k2"}),
                                        ("s3", {"id": "k3"}), ("s4", {"id": "none"})])
        finally:
            A.lander_of_commit = orig
        self.assertEqual([(r, [x["sha"] for x in shas]) for r, shas in got],
                         [({"change": "c1"}, ["s1", "s2"]), ({"change": "c2"}, ["s3"]), (None, ["s4"])])
        self.assertEqual(got[0][1][0]["subject"], "one")
        self.assertEqual(got[0][1][1]["subject"], "")

    def test_scan_due_needs_a_resolved_main_the_cursor_has_not_reached(self):
        self.assertTrue(A.scan_due("m1", None))
        self.assertTrue(A.scan_due("m2", "m1"))
        self.assertFalse(A.scan_due("m1", "m1"))
        self.assertFalse(A.scan_due("", "m1"))


class RedHeldIdlePureTest(unittest.TestCase):
    def test_progress_times_takes_the_lease_mark_and_each_diagnosed_or_landed_outcome(self):
        d = {"history": [{"outcome": "DIAGNOSED: x", "at": "2026-12-01T00:00:00Z"}, {"outcome": "gave up", "at": "2026-12-02T00:00:00Z"},
                         {"outcome": "DIAGNOSED: y", "at": "not a time"}, {"outcome": "DIAGNOSED: z"}]}
        got = A.progress_times({"progressed_at": 5}, d)
        self.assertEqual(got[0], 5.0)
        self.assertEqual(len(got), 2)  # the one readable DIAGNOSED
        self.assertEqual(A.progress_times({}, {}), [0.0])

    def test_stalled_why_waits_inside_the_window_and_names_the_stall_past_it(self):
        row = {"holder": "ses"}
        d = {"key": "k", "workflow": "wf", "line": "boom"}
        self.assertIsNone(A.stalled_why(row, d, 1000.0, 900.0, 200.0))
        why = A.stalled_why(row, d, 1000.0, 700.0, 200.0)
        self.assertTrue(why.startswith("STALLED: no progress on "))
        self.assertIn("in ses's hand", why)

    def test_is_leased_means_the_red_exists_and_is_leased(self):
        self.assertTrue(A.is_leased({"state": "leased"}))
        self.assertFalse(A.is_leased({"state": "offered"}))
        self.assertFalse(A.is_leased(None))

    def test_fix_progress_names_a_fix_pending_recorded_or_ended_red(self):
        self.assertEqual(A.fix_progress({"state": "fix-pending"}, {"fix": {"entry": "e1"}}), "fix e1")
        self.assertEqual(A.fix_progress({"state": "fix-pending"}, {}), "fix fix-pending")
        self.assertEqual(A.fix_progress({"state": "cleared"}, {}), "fix cleared")
        self.assertEqual(A.fix_progress({"state": "leased"}, {"fix": {"entry": "e2"}}), "fix e2")
        self.assertIsNone(A.fix_progress({"state": "leased"}, {}))
        self.assertIsNone(A.fix_progress(None, {"fix": {"entry": "e"}}))


class RedPureTest(unittest.TestCase):
    def test_fix_giveup_by_the_reds_kind(self):
        self.assertEqual(A.fix_giveup({}, 100.0, 50.0, 7.0), 100.0)  # not waiting for its own run
        landed = {"red_kind": "outside", "fix": {"status": "landed", "sha": "s"}}
        self.assertEqual(A.fix_giveup(landed, 100.0, 50.0, 7.0), 7.0)  # no verify deadline: the next run
        self.assertEqual(A.fix_giveup({**landed, "fix": {**landed["fix"], "verify_by": 1000, "at": 400}}, 100.0, 50.0, 7.0), 650.0)
        self.assertEqual(A.fix_giveup({**landed, "fix": {**landed["fix"], "verify_by": 1000, "verify_since": 990}}, 100.0, 50.0, 7.0), 100.0)

    def test_decided_revert_sha_waits_for_the_decision_to_age_and_needs_a_plain_gate_red(self):
        dec = {"answer": "revert abc1234 please", "at": 100}
        gate = {"gate": True}
        self.assertEqual(A.decided_revert_sha(gate, dec, 700.0, 600.0), "abc1234")
        self.assertIsNone(A.decided_revert_sha(gate, dec, 699.0, 600.0))
        self.assertIsNone(A.decided_revert_sha({}, dec, 9999.0, 600.0))
        self.assertIsNone(A.decided_revert_sha({**gate, "reverted": True}, dec, 9999.0, 600.0))
        self.assertIsNone(A.decided_revert_sha({**gate, "early": {"x": 1}}, dec, 9999.0, 600.0))
        self.assertIsNone(A.decided_revert_sha(gate, {"answer": "wait"}, 9999.0, 600.0))

    def test_decided_tier_prefers_the_crash_loop_then_a_decided_revert_then_the_blame(self):
        self.assertEqual(A.decided_tier({"crash_loop": {"stage": "deep"}}, "abc1234"), "deep")
        self.assertEqual(A.decided_tier({}, "abc1234"), "revert")
        self.assertIsNone(A.decided_tier({}, None))

    def test_stoppable_spares_a_revived_lander_unless_forced(self):
        row = {"meta": "{}", "holder": "h"}
        orig = A.lease_is_live
        A.lease_is_live = lambda r, now: r is not None
        try:
            lander = {"meta": '{"tier": "lander"}', "holder": "h"}
            self.assertTrue(A.stoppable(row, 1.0, False))
            self.assertFalse(A.stoppable(lander, 1.0, False))
            self.assertTrue(A.stoppable(lander, 1.0, True))
            self.assertFalse(A.stoppable(None, 1.0, True))
        finally:
            A.lease_is_live = orig

    def test_stop_outcome_tells_the_holder_unless_it_holds_other_reds(self):
        orig = A.lease_is_live
        A.lease_is_live = lambda r, now: True
        try:
            mine = {"meta": "{}", "holder": "h"}
            self.assertEqual(A.stop_outcome({"meta": '{"kind": "owned"}', "holder": "h"}, [mine], 1.0), ("h", False))
            self.assertEqual(A.stop_outcome(mine, [{"holder": "other"}], 1.0), ("h", True))
            self.assertEqual(A.stop_outcome(mine, [{"holder": "other"}, {"holder": "h"}], 1.0), (None, False))
        finally:
            A.lease_is_live = orig


class RecordingPinsPureTest(unittest.TestCase):
    def test_hermetic_assets_keep_only_the_per_country_pin_files(self):
        rel = {"assets": [{"name": "hermetic-pl.txt"}, {"name": "hermetic-gb.txt"}, {"name": "readme.md"}, {}]}
        self.assertEqual(A.hermetic_assets(rel), [("pl", "hermetic-pl.txt"), ("gb", "hermetic-gb.txt")])
        self.assertEqual(A.hermetic_assets(None), [])

    def test_pins_from_assets_takes_a_numeric_first_word_only(self):
        got = A.pins_from_assets([("pl", b"573 recorded\nmore"), ("gb", b"abc 1"), ("de", b""), ("fr", b"528")])
        self.assertEqual(got, {"pl": "573", "fr": "528"})

    def test_stored_payload_keeps_the_four_fields(self):
        import json
        self.assertEqual(json.loads(A.stored_payload({"at": 1, "repo": "r", "tag": "t", "pins": {"pl": "5"}, "stored": True})),
                         {"at": 1, "repo": "r", "tag": "t", "pins": {"pl": "5"}})

    def test_pins_fresh_unless_forced_or_both_ages_run_out(self):
        rec = {"at": 1000.0}
        self.assertTrue(A.pins_fresh(rec, 1100.0, 0.0, False))
        self.assertFalse(A.pins_fresh(rec, 1100.0, 0.0, True))
        self.assertFalse(A.pins_fresh(rec, 1000.0 + A.PIN_REFRESH + 1, 0.0, False))
        self.assertTrue(A.pins_fresh(rec, 1000.0 + A.PIN_REFRESH + 1, 1000.0 + A.PIN_REFRESH, False))

    def test_pins_line_names_the_runs_the_release_and_the_age(self):
        self.assertTrue(A.pins_line({}, 10.0).startswith("pins: unread"))
        line = A.pins_line({"pins": {"pl": "573", "gb": "528"}, "tag": "t1", "at": 0}, 90.0)
        self.assertTrue(line.startswith("pins: 528/573 (t1), read "))
        self.assertNotIn("STALE", line)
        self.assertIn("STALE", A.pins_line({"pins": {"pl": "1"}, "tag": "t", "at": 0}, A.PIN_STALE + 1))

    def test_pinned_run_list_prefers_the_override(self):
        self.assertEqual(A.pinned_run_list("999", {"pl": "5"}), ["999"])
        self.assertEqual(A.pinned_run_list("", {"pl": "573", "gb": "528", "de": "573"}), ["528", "573"])
        self.assertEqual(A.pinned_run_list("", {}), [])


if __name__ == "__main__":
    unittest.main()
