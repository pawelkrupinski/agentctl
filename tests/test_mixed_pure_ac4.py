"""The pure decisions split out of mixed functions (ac-mixed-4, 2026-12-23): each runs on plain values, no fake."""
import os, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(HERE), "devtools"))
import vendor, vendorsync  # noqa: E402


def grep(returncode, stdout="", stderr=""):
    return subprocess.CompletedProcess(["git", "grep"], returncode, stdout, stderr)


class QueuePureTest(unittest.TestCase):
    def test_grep_readers_lists_the_files_sorted_and_says_when_git_could_not_look(self):
        self.assertEqual(A.grep_readers(grep(0, "tip:b.sh\ntip:a.sh\nnoise\n")), (["a.sh", "b.sh"], None))
        self.assertEqual(A.grep_readers(grep(1)), ([], None))  # no match
        readers, failed = A.grep_readers(grep(128, stderr=" fatal: bad revision\n"))
        self.assertEqual((readers, failed), ([], "(git grep failed: fatal: bad revision)"))
        self.assertEqual(A.grep_readers(grep(2))[1], "(git grep failed: 2)")

    def test_with_shares_adds_the_shares_only_when_the_tree_has_the_script_and_never_mutates_the_modes(self):
        modes = {"--plan": ["sbt"]}
        self.assertEqual(A.with_shares(modes, ["a", "b"], ["l"]), {"--plan": ["sbt"], A.SHARE_KEY: ["a", "b"], "local-tests": ["l"]})
        self.assertEqual(A.with_shares(modes, None, []), {"--plan": ["sbt"], "local-tests": []})
        self.assertEqual(modes, {"--plan": ["sbt"]})

    def test_area_lines_keeps_the_lines_of_the_planned_areas_and_basic_with_sbt(self):
        text = "basic  a\nslow b\n\n  # c\nother x\n"
        self.assertEqual(A.area_lines(text, ["sbt"]), ["basic  a"])
        self.assertEqual(A.area_lines(text, ["slow"]), ["slow b"])
        self.assertEqual(A.area_lines(text, ["sbt", "other"]), ["basic  a", "other x"])
        self.assertEqual(A.area_lines("", ["sbt"]), [])

    def test_selection_verdict_names_the_first_key_that_adds_and_what_could_not_be_read(self):
        old, new = {"--plan": ["a"]}, {"--plan": ["a", "b"], "--lint-plan": []}
        self.assertEqual(A.selection_verdict(old, new), "its plan for the change adds b")  # a lint-plan mode the verify round runs adds nothing
        self.assertEqual(A.selection_verdict({}, {"--plan": []}), "its plan for the change adds a mode")
        self.assertEqual(A.selection_verdict({"--plan": ["a"]}, {"--plan": ["a", "b"]}), "its plan for the change adds b")
        self.assertIsNone(A.selection_verdict({"--plan": ["a", "b"]}, {"--plan": ["a"]}))
        self.assertEqual(A.selection_verdict(None, new), "its selection at the full check cannot be read")
        self.assertEqual(A.selection_verdict(old, None), "its selection cannot be read")


class ConditionsPureTest(unittest.TestCase):
    def test_workflow_verdict_judges_the_newest_decided_run_and_cannot_tell_without_one(self):
        snap = {"latest": {"ci": {"conclusion": "success", "number": 7}, "slow": {"conclusion": "failure", "number": 3}}}
        self.assertEqual(A.workflow_verdict(snap, "ci"), (True, "ci #7 success"))
        self.assertEqual(A.workflow_verdict(snap, "slow"), (False, "slow #3 failure"))
        with self.assertRaises(A.CannotTell) as none:
            A.workflow_verdict(None, "ci")
        self.assertEqual(str(none.exception), "no fresh CI-state snapshot")
        with self.assertRaises(A.CannotTell) as unrun:
            A.workflow_verdict({"latest": {}}, "ci")
        self.assertEqual(str(unrun.exception), "no decided run of ci on main in the snapshot")

    def test_ls_remote_verdict_needs_exit_0_and_main_listed(self):
        self.assertEqual(A.ls_remote_verdict(0, "abc\trefs/heads/main\n", "", "origin"), (True, "git ls-remote origin main: exit 0 ok"))
        self.assertEqual(A.ls_remote_verdict(0, "", "", "origin")[0], False)
        self.assertEqual(A.ls_remote_verdict(128, "refs/heads/main", "x" * 200 + "no route", "origin"),
                         (False, f"git ls-remote origin main: exit 128 {'x' * 112}no route"))

    def test_waiting_verdict_is_good_when_the_last_round_is_after_since(self):
        self.assertEqual(A.waiting_verdict({"at": 100.0}, 50)[0], True)
        self.assertEqual(A.waiting_verdict({"at": 100.0}, 100)[0], False)
        self.assertEqual(A.waiting_verdict(None, None), (False, "no good round yet"))
        self.assertEqual(A.waiting_verdict({}, 0)[1], "no good round yet")

    def test_pending_mark_keeps_first_and_last_while_young_and_clears_when_old(self):
        self.assertEqual(A.pending_mark(None, 100, 60, 600), ('{"first": 100, "last": 100}', True))
        self.assertEqual(A.pending_mark('{"first": 100, "last": 120}', 150, 60, 600), ('{"first": 100, "last": 150}', True))
        self.assertEqual(A.pending_mark('{"first": 100, "last": 120}', 160, 60, 600), ("", False))  # first sighting 60 s old
        self.assertEqual(A.pending_mark("", 200, 0.5, 600), ('{"first": 200, "last": 200}', True))  # a first sighting is pending

    def test_pending_mark_starts_afresh_when_the_last_sighting_lapsed(self):
        self.assertEqual(A.pending_mark('{"first": 100, "last": 110}', 900, 60, 600), ('{"first": 900, "last": 900}', True))

    def test_pending_mark_raises_on_a_garbled_mark_for_the_caller_to_say_so(self):
        with self.assertRaises(ValueError):
            A.pending_mark("{not json", 1, 60, 600)


class VendorPureTest(unittest.TestCase):
    def test_table_rows_skip_blank_and_comment_lines_and_refuse_a_short_row(self):
        text = "# header\n\ncopy/a\tsrc/a\tdead\ncopy/b\tsrc/b\tbeef\n"
        self.assertEqual(vendor.table_rows(text), [("copy/a", "src/a", "dead"), ("copy/b", "src/b", "beef")])
        with self.assertRaises(ValueError):
            vendor.table_rows("copy\tonly-two\n")

    def test_comment_lines_are_the_header_with_their_newlines(self):
        self.assertEqual(vendor.comment_lines("# a\nrow\t1\t2\n# b\n"), "# a\n# b\n")
        self.assertEqual(vendor.comment_lines(""), "")

    def test_containing_keeps_the_lines_naming_the_marker(self):
        self.assertEqual(vendor.containing(["a: edited here", "b: drifted from movies", "c: missing"], vendor.EDITED), ["a: edited here"])

    def test_copy_problems_names_missing_edited_and_drifted_copies(self):
        self.assertEqual(vendor.copy_problems("c", "s", "r", None, "-"), ["c: missing"])
        self.assertEqual(vendor.copy_problems("c", "s", "r", "r", "-"), [])  # no movies checkout: nothing to drift from
        self.assertEqual(vendor.copy_problems("c", "s", "r", "r", "r"), [])
        edited = vendor.copy_problems("c", "s", "r", "x", "-")
        self.assertEqual(len(edited), 1)
        self.assertIn(vendor.EDITED, edited[0])
        both = vendor.copy_problems("c", "s", "r", "x", "y")
        self.assertEqual([vendor.EDITED in p for p in both], [True, False])
        self.assertIn(vendor.DRIFTED, both[1])

    def test_grown_lines_name_each_baseline_row_that_is_no_fall(self):
        before = {"q.tsv": {("mixed", "a.py:f"): "5", ("limit", "mixed"): "0"}}
        after = {"q.tsv": {("mixed", "a.py:f"): "4", ("mixed", "a.py:g"): "3", ("limit", "mixed"): "0"}}
        self.assertEqual(vendorsync.grown_lines(before, after), ["q.tsv: mixed a.py:g 3"])
        self.assertEqual(vendorsync.grown_lines(before, before), [])


class WorktreeLifePureTest(unittest.TestCase):
    def test_markers_named_pairs_each_nonblank_answer_with_its_operation(self):
        paths = [f"/r/.git/{n}" for n, _ in A.GIT_IN_PROGRESS]
        paths[1] = "  "
        named = A.markers_named(paths)
        self.assertEqual([n for n, _p in named], ["rebase", "cherry-pick", "revert", "merge"])
        self.assertEqual(named[0], ("rebase", "/r/.git/rebase-merge"))
        self.assertEqual(A.markers_named([]), [])

    def test_git_path_args_ask_git_for_every_marker_in_order(self):
        self.assertEqual(A.GIT_PATH_ARGS[:4], ("--git-path", "rebase-merge", "--git-path", "rebase-apply"))
        self.assertEqual(len(A.GIT_PATH_ARGS), 2 * len(A.GIT_IN_PROGRESS))

    def test_left_detached_needs_a_branch_before_and_none_now(self):
        self.assertTrue(A.left_detached("fix", None))
        self.assertFalse(A.left_detached("fix", "fix"))
        self.assertFalse(A.left_detached(None, None))
        self.assertFalse(A.left_detached("", None))

    def test_retirable_is_a_linked_tree_without_commits_past_main(self):
        tree = A.TreeState("/r", "h", "b", "", False)
        self.assertTrue(A.retirable(tree))
        self.assertFalse(A.retirable(tree._replace(unmerged=True)))
        self.assertFalse(A.retirable(None))


if __name__ == "__main__":
    unittest.main()
