"""THE LIVE REGISTRY'S DECISIONS, plain: the pure functions live.py splits out of its reads (no fakes), and the livefiles
leaf over a real temporary tree."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)
from agentctl import live, livefiles  # noqa: E402


class LiveDecisionsTest(unittest.TestCase):
    def test_a_path_is_shaped_when_it_is_a_non_empty_absolute_string_without_nul(self):
        for path, want in (("/a/b.jsonl", True), ("", False), ("rel/a.jsonl", False), ("/a\0b", False), (None, False), (7, False)):
            self.assertEqual(want, live.transcript_path_shaped(path), repr(path))

    def test_only_a_jsonl_file_of_this_user_under_the_root_is_streamable(self):
        stat = livefiles.TranscriptStat
        root = "/home/.claude/projects/"
        for found, want in ((stat(root + "p/a.jsonl", True, True), root + "p/a.jsonl"),
                            (stat(root + "p/a.txt", True, True), None), (stat("/else/a.jsonl", True, True), None),
                            (stat(root + "p/a.jsonl", False, True), None), (stat(root + "p/a.jsonl", True, False), None),
                            (None, None)):
            self.assertEqual(want, live.streamable_transcript(found, root), repr(found))

    def test_a_session_id_is_letters_digits_dash_and_underscore_up_to_100(self):
        for session, want in (("abc-1_2", True), ("", False), (None, False), ("a/b", False), ("a" * 101, False)):
            self.assertEqual(want, live.session_id_ok(session), repr(session))

    def test_a_fixer_record_is_named_fixer_json_or_fixer_n_json(self):
        self.assertEqual("1", live.fixer_record_number("/R/9/fixer.json"))
        self.assertEqual("3", live.fixer_record_number("/R/9/fixer-3.json"))
        self.assertIsNone(live.fixer_record_number("/R/9/fixerx.json"))
        self.assertEqual([("/R/1/fixer.json", "1"), ("/R/2/fixer-2.json", "2")],
                         live.fixer_records_named(["/R/1/fixer.json", "/R/3/other.json", "/R/2/fixer-2.json"]))

    def test_a_fixer_names_its_transcript_or_a_jsonl_log(self):
        self.assertEqual("/t.jsonl", live.fixer_logged_transcript({"transcript": "/t.jsonl", "log": "/l.jsonl"}))
        self.assertEqual("/l.jsonl", live.fixer_logged_transcript({"log": "/l.jsonl"}))
        self.assertIsNone(live.fixer_logged_transcript({"log": "/l.log"}))

    def test_dispatch_records_without_a_session_drop_and_the_newest_comes_first(self):
        records = [{"session": "a", "epoch": 1}, None, {"epoch": 9}, {"session": "b", "epoch": 3}, {"session": "c"}]
        self.assertEqual(["b", "a", "c"], [r["session"] for r in live.with_session(records)])

    def test_a_session_row_label(self):
        self.assertEqual("session abcdef12", live.session_label({"session": "abcdef123456"}))
        self.assertEqual("session abcdef12 · ag · do it",
                         live.session_label({"session": "abcdef123456", "agent": "ag", "purpose": "do it"}))

    def test_leased_entries_drop_the_id_and_the_transcript_from_the_fields(self):
        self.assertEqual([("s", "/t", {"kind": "k"})], live.leased_entries({"s": {"id": "s", "transcript": "/t", "kind": "k"}}))

    def test_the_registry_is_read_again_when_fresh_asked_never_read_or_past_the_ttl(self):
        now = 1000.0
        self.assertTrue(live.registry_due(True, {"reg": {}, "at": now}, now))
        self.assertTrue(live.registry_due(False, {}, now))
        self.assertTrue(live.registry_due(False, {"reg": {}, "at": now - live.LIVE_REGISTRY_TTL}, now))
        self.assertFalse(live.registry_due(False, {"reg": {}, "at": now - 1}, now))

    def test_a_known_entry_is_kept_only_while_its_transcript_streams(self):
        e = {"transcript": "/t"}
        self.assertEqual(e, live.keep_streamable(e, "/t"))
        self.assertIsNone(live.keep_streamable(e, None))
        self.assertIsNone(live.keep_streamable(None, None))

    def test_only_agent_ids_are_looked_up(self):
        for aid, want in (("fixer-12-1", True), ("session-abc", True), ("task-x_y", True), ("other-1", False), (None, False), ("../x", False)):
            self.assertEqual(want, live.agent_id_ok(aid), repr(aid))

    def test_extra_rows_are_newest_first_and_capped(self):
        rows = [(float(i), {"n": i}) for i in range(live.LIVE_ROWS_MAX + 3)] + [None]
        got = live.newest_extra_rows(rows)
        self.assertEqual(live.LIVE_ROWS_MAX, len(got))
        self.assertEqual(live.LIVE_ROWS_MAX + 2, got[0]["n"])

    def test_registered_entries_no_row_shows_leave_the_fixers_out(self):
        reg = {"a": {"id": "a", "kind": "session"}, "b": {"id": "b", "kind": "fixer"}, "c": {"id": "c", "kind": "subagent"}}
        self.assertEqual(["c"], [e["id"] for e in live.unshown_entries(reg, {"a"})])


class LiveFilesTest(unittest.TestCase):
    def test_the_leaf_reads_a_real_tree(self):
        with tempfile.TemporaryDirectory() as d:
            real = os.path.realpath(d)
            path = os.path.join(real, "a.jsonl")
            open(path, "w").close()
            link = os.path.join(real, "link.jsonl")
            os.symlink(path, link)
            self.assertEqual(livefiles.TranscriptStat(path, True, True), livefiles.stat_transcript(link))
            self.assertEqual([path], livefiles.glob_paths(os.path.join(real, "a.*")))
            self.assertTrue(livefiles.lstat_owned(path))
            self.assertFalse(livefiles.lstat_owned(os.path.join(real, "gone")))
            self.assertEqual(path, livefiles.existing_file(path))
            self.assertIsNone(livefiles.existing_file(real))
            self.assertIsNone(livefiles.existing_file(None))
            self.assertIsNone(livefiles.session_in_project("s", ""))


if __name__ == "__main__":
    unittest.main()
