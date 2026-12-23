"""The pure decisions split out of mixed functions (ac-mixed-7, 2026-12-23): each runs on plain values, no fake."""
import os, sys, types, unittest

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


class InvariantDutiesPureTest(unittest.TestCase):
    def test_w5_verdict_compares_the_beat_age_and_cannot_tell_without_a_beat(self):
        self.assertEqual(A.w5_verdict(10.0, 60.0), (True, "the processor's duties beat 10 s ago"))
        self.assertEqual(A.w5_verdict(60.0, 60.0)[0], False)
        with self.assertRaises(A.CannotTell):
            A.w5_verdict(None, 60.0)

    def test_wm_verdict_compares_the_beat_age_and_cannot_tell_without_a_beat(self):
        self.assertTrue(A.wm_verdict(10.0, 60.0)[0])
        self.assertFalse(A.wm_verdict(61.0, 60.0)[0])
        with self.assertRaises(A.CannotTell):
            A.wm_verdict(None, 60.0)

    def test_w7_verdict_is_clear_without_events_behind_the_cursor_and_late_past_the_limit(self):
        self.assertEqual(A.w7_verdict([], 100.0, 30.0), (True, "the sync is up to date with the event feed"))
        ok, why = A.w7_verdict([{"at": 50.0, "seq": 7}], 100.0, 30.0)
        self.assertFalse(ok)
        self.assertIn("#7 unprojected", why)
        self.assertTrue(A.w7_verdict([{"at": 80.0, "seq": 7}], 100.0, 30.0)[0])

    def test_w6_overdue_keeps_old_unnotified_escalations_only(self):
        ev = [{"severity": "escalate", "at": 10.0}, {"severity": "info", "at": 10.0},
              {"severity": "escalate", "at": 10.0, "notified_at": 20.0}, {"severity": "escalate", "at": 95.0}]
        self.assertEqual(A.w6_overdue(ev, 100.0, 30.0), [ev[0]])

    def test_w6_verdict_waits_for_a_notifier_that_has_not_run_since(self):
        due = [{"at": 10.0, "text": "boom"}]
        self.assertEqual(A.w6_verdict([], 100.0, 100.0, 30.0), (True, "every escalation was notified"))
        self.assertEqual(A.w6_verdict(due, 90.0, 100.0, 30.0), (False, "1 escalation(s) not notified: boom"))  # it ran 80 s after
        with self.assertRaises(A.CannotTell):
            A.w6_verdict(due, 20.0, 100.0, 30.0)  # it ran 10 s after the escalation: within the limit, not late
        self.assertFalse(A.w6_verdict(due, 0.0, 100.0, 30.0)[0])  # never stamped: late


class FixerSessionRunPureTest(unittest.TestCase):
    def test_unclaimed_state_by_window_note_transcript_and_what_was_said(self):
        U = A.Unclaimed
        self.assertIs(A.unclaimed_state(10.0, 60.0, None, False, False), U.NOTHING)  # within the window
        self.assertIs(A.unclaimed_state(100.0, 60.0, "doing x", False, False), U.NOTHING)  # it noted what it does
        self.assertIs(A.unclaimed_state(100.0, 60.0, None, False, False), U.NEVER_STARTED)
        self.assertIs(A.unclaimed_state(100.0, 60.0, None, True, False), U.WORKING)
        self.assertIs(A.unclaimed_state(100.0, 60.0, None, True, True), U.NOTHING)  # said once

    def test_never_claimed_text_only_for_a_session_that_never_started(self):
        self.assertIsNone(A.never_claimed_text(A.Unclaimed.WORKING, "b1", 60.0, "x"))
        self.assertTrue(A.never_claimed_text(A.Unclaimed.NEVER_STARTED, "b1", 60.0, "gone").startswith("NOT STARTED: session b1 never claimed in"))

    def test_last_words_are_the_last_three_non_blank_lines(self):
        self.assertEqual(A.last_words("a\nb\nc\nd"), "b | c | d")
        self.assertEqual(A.last_words("a\n\nb\nc\n\nd\n"), "c | d")  # the cut is at three LINES, blanks dropped after it
        self.assertEqual(A.last_words(""), "")

    def test_launch_cwd_prefers_an_existing_configured_directory(self):
        self.assertEqual(A.launch_cwd("/lander", True, "/wt"), "/lander")
        self.assertEqual(A.launch_cwd("/lander", False, "/wt"), "/wt")
        self.assertEqual(A.launch_cwd(None, False, "/wt"), "/wt")

    def test_session_over_when_its_turn_ended_or_it_was_missing_three_polls(self):
        self.assertTrue(A.session_over(True, 0))
        self.assertTrue(A.session_over(False, 3))
        self.assertFalse(A.session_over(False, 2))

    def test_adoptable_needs_a_listed_session_id_and_no_transcript_yet(self):
        self.assertTrue(A.adoptable({"sessionId": "s"}, {}))
        self.assertFalse(A.adoptable({"sessionId": "s"}, {"transcript": "/t"}))
        self.assertFalse(A.adoptable({}, {}))
        self.assertFalse(A.adoptable(None, {}))

    def test_adopted_fields_add_the_log_only_with_a_transcript(self):
        self.assertEqual(A.adopted_fields("s", "/t"), {"session": "s", "transcript": "/t", "log": "/t"})
        self.assertEqual(A.adopted_fields("s", None), {"session": "s", "transcript": None})

    def test_timed_out_past_the_wall_time_only(self):
        self.assertEqual(A.timed_out(3601.0, 3600.0), "TIMED OUT after 60 min (maximum wall time)")
        self.assertIsNone(A.timed_out(3600.0, 3600.0))

    def test_launch_failed_line_names_the_lander_change_and_the_run(self):
        self.assertEqual(A.launch_failed_line("x" * 500, {"change": "c1"}, "Main", 12),
                         f"LAUNCH FAILED: {'x' * 400} (reviving the lander of c1, Main #12)")


class CodeRestartPureTest(unittest.TestCase):
    def test_failure_text_is_the_last_output_line_of_a_failed_step(self):
        self.assertIsNone(A.failure_text("py_compile", 0, "noise"))
        self.assertEqual(A.failure_text("py_compile", 1, "a\nb\n"), "py_compile: b")
        self.assertEqual(A.failure_text("--selftest", 2, ""), "--selftest: failed")
        self.assertEqual(A.failure_text("s", 1, "z" * 300), "s: " + "z" * 160)

    def test_check_due_every_interval(self):
        self.assertTrue(A.check_due(100.0, 90.0, 10.0))
        self.assertFalse(A.check_due(99.0, 90.0, 10.0))

    def test_code_changed_needs_code_that_is_not_the_started_code(self):
        self.assertFalse(A.code_changed(""))
        self.assertFalse(A.code_changed(A.START_CODE))
        self.assertTrue(A.code_changed(A.START_CODE + "x"))

    def test_restart_argv_given_else_first_owners_else_this_process(self):
        owned = [types.SimpleNamespace(argv=["watch", "1"])]
        self.assertEqual(A.restart_argv(["a"], owned), ["a"])
        self.assertEqual(A.restart_argv([], owned), [])
        self.assertEqual(A.restart_argv(None, owned), ["watch", "1"])
        self.assertEqual(A.restart_argv(None, []), sys.argv[1:])


class LanderTranscriptPureTest(unittest.TestCase):
    def test_json_entries_skip_bad_lines_and_the_cut_first_one(self):
        text = '{"a": 1}\nnot json\n{"b": 2}'
        self.assertEqual(A.json_entries(text, False), [{"a": 1}, {"b": 2}])
        self.assertEqual(A.json_entries(text, True), [{"b": 2}])

    def test_land_calls_in_finds_calls_not_mentions(self):
        def entry(cmd, ts="t1"):
            return {"timestamp": ts, "message": {"content": [{"type": "tool_use", "input": {"command": cmd}}]}}
        got = A.land_calls_in([entry("agentctl land --wt x"), entry("agentctl land status"), entry("echo hi"), {"message": 3}])
        self.assertEqual(got, [("t1", "agentctl land --wt x")])

    def test_first_cwd_is_the_first_line_that_says(self):
        self.assertEqual(A.first_cwd(['{"x": 1}', "junk", "[1]", '{"cwd": "/a"}', '{"cwd": "/b"}']), "/a")
        self.assertIsNone(A.first_cwd(['{"cwd": ""}', "junk"]))
        self.assertIsNone(A.first_cwd([]))

    def test_written_lately_within_the_window(self):
        self.assertTrue(A.written_lately(1000.0, 1000.0 - A.LANDER_TRANSCRIPT_WINDOW))
        self.assertFalse(A.written_lately(1000.0, 1000.0 - A.LANDER_TRANSCRIPT_WINDOW - 1))

    def test_chosen_transcript_prefers_the_newest_land_call_and_names_a_subagent(self):
        self.assertEqual(A.chosen_transcript("/p/s/subagents/agent-ab12.jsonl", ["/p/s.jsonl"]), ("/p/s/subagents/agent-ab12.jsonl", "ab12"))
        self.assertEqual(A.chosen_transcript(None, ["/p/s.jsonl"]), ("/p/s.jsonl", None))
        self.assertEqual(A.chosen_transcript(None, []), (None, None))


if __name__ == "__main__":
    unittest.main()
