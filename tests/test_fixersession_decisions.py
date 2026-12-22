"""A FIXER'S BACKGROUND SESSION, plain: the pure functions fixersession splits out of its file, process and environment work
(no fakes), and the fixersessionio leaf over a real temporary tree, real child processes and the real environment."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)
from agentctl import fixersession as fs, fixersessionio as io, fixerturn as ft, core  # noqa: E402


def entry(kind, **more):
    return json.dumps({"type": kind, **more}) + "\n"


class TrustTest(unittest.TestCase):
    def test_the_config_file_is_in_the_config_dir_when_set_else_in_home(self):
        self.assertEqual("/c/.claude.json", fs.claude_json_path("/c"))
        self.assertEqual(os.path.join(fs.HOME, ".claude.json"), fs.claude_json_path(None))

    def test_trust_covers_the_path_up_to_its_top_and_the_main_checkout(self):
        main, cands = fs.trust_roots("/r/wt/sub", ["/r/wt", "/r/.git"])
        self.assertEqual("/r", main)
        self.assertEqual({"/r", "/r/wt/sub", "/r/wt"}, cands)

    def test_a_path_git_cannot_place_is_its_own_top_and_main(self):
        self.assertEqual(("/x/y", {"/x/y"}), fs.trust_roots("/x/y", []))

    def test_projects_are_a_dict_in_a_config_that_is_one(self):
        self.assertEqual({"/a": {}}, fs.trust_projects({"projects": {"/a": {}}}))
        for config in (None, [], {"projects": []}, {}):
            self.assertIsNone(fs.trust_projects(config), repr(config))

    def test_a_verdict_needs_projects_and_a_directory_asked_for_only_then(self):
        asked = []

        def exists(path):
            asked.append(path)
            return True
        self.assertFalse(fs.trust_judgeable(None, "/p", exists))
        self.assertFalse(fs.trust_judgeable({}, None, exists))
        self.assertEqual([], asked)
        self.assertTrue(fs.trust_judgeable({}, "/p", exists))
        self.assertEqual(["/p"], asked)

    def test_a_dir_is_trusted_only_when_its_project_says_the_dialog_was_accepted(self):
        projects = {"/a": {"hasTrustDialogAccepted": True}, "/b": {"hasTrustDialogAccepted": "yes"}, "/c": "x"}
        self.assertTrue(fs.trusted_by(projects, {"/z", "/a"}))
        self.assertFalse(fs.trusted_by(projects, {"/b", "/c", "/z"}))
        self.assertFalse(fs.trusted_by(None, {"/a"}))


class ClaudeOutputTest(unittest.TestCase):
    def test_a_started_session_names_its_id_else_the_reason(self):
        self.assertEqual(("abcdef12", ""), fs.start_outcome(0, "backgrounded abcdef12\n", ""))
        self.assertEqual((None, "exit 1: Workspace not trusted"), fs.start_outcome(1, "", "Workspace not trusted\n"))
        self.assertEqual((None, "exit 2: out"), fs.start_outcome(2, "out\n", ""))

    def test_agent_rows_are_the_list_a_successful_run_printed(self):
        self.assertEqual([{"id": "a"}], fs.parse_agent_rows(0, '[{"id": "a"}]'))
        for rc, out in ((1, "[]"), (0, "{}"), (0, "not json"), (0, "")):
            self.assertIsNone(fs.parse_agent_rows(rc, out), (rc, out))

    def test_a_session_is_found_by_id_or_session_id_prefix_and_an_unread_list_says_nothing(self):
        rows = [{"id": "x1", "sessionId": "abcdef"}, {"id": "x2"}]
        self.assertEqual(rows[0], fs.session_row(rows, "abc"))
        self.assertEqual(rows[1], fs.session_row(rows, "x2"))
        self.assertIsNone(fs.session_row(rows, "zzz"))
        self.assertEqual({}, fs.session_row(None, "x1"))


class TurnTest(unittest.TestCase):
    def test_where_a_turn_stands(self):
        turn = {"final": "", "pending": [], "closed": False}
        self.assertEqual("no", ft.turn_standing(turn, False))
        self.assertEqual("quiet", ft.turn_standing(turn, True))
        self.assertEqual("quiet", ft.turn_standing({**turn, "closed": True}, False))
        self.assertEqual("no", ft.turn_standing({**turn, "closed": True, "pending": ["b1"]}, False))
        self.assertEqual("yes", ft.turn_standing({**turn, "final": "GAVE UP: no way", "closed": True, "pending": ["b1"]}, False))

    def test_a_wait_mark_names_the_pending_tasks_and_changes_every_period(self):
        self.assertEqual("", ft.wait_mark([], 100, 10))
        self.assertEqual(":waiting a,b @10", ft.wait_mark(["a", "b"], 100, 10))
        self.assertNotEqual(ft.wait_mark(["a"], 100, 10), ft.wait_mark(["a"], 110, 10))

    def test_a_session_works_when_listed_not_ended_and_alive(self):
        self.assertFalse(ft.session_working(None))
        self.assertFalse(ft.session_working({"state": "done", "pid": os.getpid()}))
        self.assertFalse(ft.session_working({"state": "working", "pid": 2 ** 22 + 12345}))
        self.assertTrue(ft.session_working({"state": "working", "pid": os.getpid()}))

    def test_a_transcript_is_expected_of_a_listed_session_with_a_path(self):
        self.assertTrue(ft.transcript_expected({"state": "x"}, "/p"))
        self.assertFalse(ft.transcript_expected({}, "/p"))
        self.assertFalse(ft.transcript_expected({"state": "x"}, None))

    def test_a_conversation_is_a_user_or_assistant_entry_with_a_message(self):
        meta = entry("summary", summary="s")
        talk = entry("user", message={"content": "hi"})
        self.assertTrue(fs.has_conversation([meta, "torn {", talk]))
        self.assertFalse(fs.has_conversation([meta, entry("user"), entry("assistant", message={}), "[]"]))
        self.assertFalse(fs.has_conversation([]))

    def test_the_last_assistant_text_is_the_last_non_blank_one(self):
        def said(text):
            return entry("assistant", message={"content": [{"type": "text", "text": text}]})
        self.assertEqual("two", fs.last_assistant_text([said("one"), said("two"), said("  "), "torn"]))
        self.assertEqual("", fs.last_assistant_text([entry("user", message={"content": "x"})]))

    def test_the_store_token_is_replaced_by_a_new_one_else_put_back(self):
        self.assertEqual(("new", "new"), fs.reauth_outcome("old", "new"))
        self.assertEqual(("new", "new"), fs.reauth_outcome(None, "new"))
        self.assertEqual(("old", None), fs.reauth_outcome("old", "old"))
        self.assertEqual(("old", None), fs.reauth_outcome("old", None))
        self.assertEqual((None, None), fs.reauth_outcome(None, None))


class SessionIoTest(unittest.TestCase):
    def test_the_leaf_reads_a_real_tree(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.jsonl")
            with open(path, "w") as f:
                f.write("a\nb\n")
            gone = os.path.join(d, "gone.jsonl")
            self.assertEqual(["a\n", "b\n"], list(io.transcript_lines(path)))
            self.assertEqual([], list(io.transcript_lines(gone, missing_ok=True)))
            self.assertEqual([], list(io.transcript_lines(None, missing_ok=True)))
            with self.assertRaises(FileNotFoundError):
                list(io.transcript_lines(gone))
            self.assertEqual(["a\n", "b\n"], list(io.transcript_lines_quiet(path)))
            self.assertEqual([], list(io.transcript_lines_quiet(gone)))
            self.assertEqual(4, io.file_stamp(path)[0])
            with self.assertRaises(OSError):
                io.file_stamp(gone)
            self.assertTrue(core.dir_exists(d))
            self.assertTrue(core.path_exists(path))
            self.assertFalse(core.path_exists(None))
            self.assertFalse(core.path_exists(gone))

    def test_the_leaf_runs_a_process_and_reaches_the_environment(self):
        r = io.run_process(["echo", "hi"], text=True, timeout=30)
        self.assertEqual((0, "hi\n"), (r.returncode, r.stdout))
        name = "AGENTCTL_TEST_FIXERSESSIONIO"
        io.set_env(name, "v")
        try:
            self.assertEqual("v", io.pop_env(name))
            self.assertIsNone(io.pop_env(name))
        finally:
            os.environ.pop(name, None)


if __name__ == "__main__":
    unittest.main()
