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

    def test_lost_branch_is_the_branch_before_when_none_is_checked_out_now(self):
        self.assertEqual(A.lost_branch("fix", None), "fix")
        self.assertIsNone(A.lost_branch("fix", "fix"))
        self.assertIsNone(A.lost_branch("fix", "other"))
        self.assertIsNone(A.lost_branch(None, None))
        self.assertIsNone(A.lost_branch("", None))

    def test_retirable_is_a_linked_tree_without_commits_past_main(self):
        tree = A.TreeState("/r", "h", "b", "", False)
        self.assertTrue(A.retirable(tree))
        self.assertFalse(A.retirable(tree._replace(unmerged=True)))
        self.assertFalse(A.retirable(None))


class WaitingDirPureTest(unittest.TestCase):
    def test_in_seq_order_drops_unreadable_records_and_puts_an_entry_without_seq_last(self):
        records = [{"id": "c", "seq": 3}, None, {"id": "n"}, {"id": "a", "seq": 1}, {"id": "z", "seq": 0}]
        self.assertEqual([e["id"] for e in A.in_seq_order(records)], ["z", "a", "c", "n"])
        self.assertEqual(A.in_seq_order([None]), [])

    def test_in_states_keeps_the_entries_in_those_states_only(self):
        entries = [{"id": 1, "status": "waiting"}, {"id": 2, "status": "queued"}, {"id": 3}, {"id": 4, "status": "landed"}]
        self.assertEqual([e["id"] for e in A.in_states(entries, ("waiting",))], [1])
        self.assertEqual([e["id"] for e in A.in_states(entries, A.QUEUED)], [2])
        self.assertEqual([e["id"] for e in A.in_states(entries, A.ENTRY_OPEN)], [e["id"] for e in entries if e.get("status") in A.ENTRY_OPEN])

    def test_carried_entry_needs_an_item_whose_data_carries_a_record(self):
        carried = {"id": "7", "state": "queued", "data": {A.RECORD_KEY: {"seq": 4, "branch": "b"}}}
        self.assertEqual(A.carried_entry(carried), {"seq": 4, "branch": "b", "id": "7", "status": "queued"})
        self.assertIsNone(A.carried_entry({"id": "8", "state": "landed", "data": {"seq": 2}}))
        self.assertIsNone(A.carried_entry({"id": "8", "state": "landed", "data": None}))
        self.assertIsNone(A.carried_entry(None))

    def test_keep_disk_decision_copies_a_final_disk_status_over_a_non_final_one_only(self):
        e = {"id": "1", "status": "queued"}
        A.keep_disk_decision(e, {"status": "landed", "why": "w", "landed_sha": "abc", "noise": 1})
        self.assertEqual(e, {"id": "1", "status": "landed", "why": "w", "landed_sha": "abc"})
        decided = {"id": "1", "status": "cancelled"}
        A.keep_disk_decision(decided, {"status": "landed"})  # both final: the writer's stands
        self.assertEqual(decided["status"], "cancelled")
        open_entry = {"id": "1", "status": "queued"}
        A.keep_disk_decision(open_entry, {"status": "checking"})
        self.assertEqual(open_entry["status"], "queued")
        A.keep_disk_decision(open_entry, {})
        self.assertEqual(open_entry["status"], "queued")

    def test_status_moved_is_a_status_the_file_does_not_say(self):
        self.assertTrue(A.status_moved({"status": "landed"}, {"status": "queued"}))
        self.assertTrue(A.status_moved({"status": "queued"}, {}))
        self.assertFalse(A.status_moved({"status": "queued"}, {"status": "queued"}))
        self.assertFalse(A.status_moved({}, {"status": "queued"}))


class RemoteStorePureTest(unittest.TestCase):
    def test_machine_of_names_the_laptop_for_the_sync_role_on_macos_only(self):
        self.assertEqual(A.machine_of("sync", "darwin"), "laptop")
        self.assertIsNone(A.machine_of("sync", "linux"))
        self.assertIsNone(A.machine_of("server", "darwin"))

    def test_unreachable_line_names_the_tunnel_only_for_the_default_store(self):
        err = OSError("x" * 300)
        default = A.unreachable_line("http://localhost:3014", True, err)
        self.assertIn("through the laptop's ssh tunnel to ci-runner's store", default)
        self.assertIn("did not answer: " + "x" * 200 + ";", default)
        other = A.unreachable_line("http://store:1", False, err)
        self.assertNotIn("tunnel to ci-runner", other)
        self.assertTrue(other.startswith("agentctl: STORE UNREACHABLE: http://store:1 did not answer"))


class EscalationsPureTest(unittest.TestCase):
    AGENT_KIND = {"kind": "INVARIANT", "key": "invariant-W1", "text": "an unlanded change"}

    def test_stale_offer_reason_is_cleared_owner_only_or_red_fixer_else_none(self):
        self.assertEqual(A.stale_offer_reason(None), "cleared")
        self.assertEqual(A.escalation_route(self.AGENT_KIND).mode, A.TO_AGENT)  # the fixture's kind goes to an agent
        self.assertIsNone(A.stale_offer_reason({"data": self.AGENT_KIND}))
        self.assertEqual(A.stale_offer_reason({"data": {"kind": "NO SUCH KIND", "key": "k"}}), "owner-only")
        covered = dict(self.AGENT_KIND, text=f"{A.FIXER_AT_WORK} an unlanded change")
        self.assertEqual(A.stale_offer_reason({"data": covered}), "red-fixer")

    def test_gave_up_line_lists_each_try_and_cuts_the_condition_text(self):
        route = A.EscalationRoute(A.TO_AGENT, "why", tries=2)
        rec = {"tries": [{"try": 1, "outcome": "ENDED: x", "worktree": "/w/1"}, {"try": 2, "outcome": "TIMED OUT: y"}]}
        line = A.gave_up_line("STALLED", {"key": "k", "text": "t" * 400}, route, rec)
        self.assertEqual(line, "ESCALATION GAVE UP: STALLED k: WAITING ON YOU: 2 agent tries did not clear it "
                               f"-- try 1: ENDED: x (/w/1); try 2: TIMED OUT: y (no worktree). The condition: {'t' * 300}")


class WorktreesPureTest(unittest.TestCase):
    def test_listed_worktrees_reads_porcelain_blocks_with_valueless_keys_true(self):
        text = "worktree /r\nHEAD abc\nbranch refs/heads/main\n\nworktree /r-wt-a\nHEAD def\ndetached\n"
        self.assertEqual(A.listed_worktrees(text), [{"worktree": "/r", "HEAD": "abc", "branch": "refs/heads/main"},
                                                    {"worktree": "/r-wt-a", "HEAD": "def", "detached": True}])
        self.assertEqual(A.listed_worktrees(""), [])

    def test_merge_proof_names_an_ancestor_or_patch_equivalent_landing_and_nothing_else(self):
        self.assertEqual(A.merge_proof("ancestor", 3, "origin"), "ancestor of origin/main")
        self.assertEqual(A.merge_proof("patch-equivalent", 3, "origin"),
                         "all 3 commit(s) patch-equivalent on origin/main (by patch-id or changed lines)")
        self.assertIsNone(A.merge_proof(None, 3, "origin"))
        self.assertIsNone(A.merge_proof("unknown", 0, "origin"))

    def test_excludes_to_add_skips_the_names_the_file_lists_as_whole_words(self):
        self.assertEqual(A.excludes_to_add("a\nb\n", ["a", "c", "ab"]), ["c", "ab"])
        self.assertEqual(A.excludes_to_add("", ["a"]), ["a"])


class CloneHealPureTest(unittest.TestCase):
    def test_fetch_corruption_says_corrupt_cannot_tell_or_nothing(self):
        self.assertIsNone(A.fetch_corruption(0, "warning: ignored", "origin"))
        bad = A.fetch_corruption(128, "fatal: loose object abc is corrupt\n", "origin")
        self.assertEqual(bad, "git fetch origin main: fatal: loose object abc is corrupt")
        with self.assertRaises(A.CannotTell) as net:
            A.fetch_corruption(128, "fatal: unable to access: Could not resolve host\n", "origin")
        self.assertEqual(str(net.exception), "git fetch origin main: fatal: unable to access: Could not resolve host")
        with self.assertRaises(A.CannotTell):
            A.fetch_corruption(1, None, "origin")

    def test_repaired_line_says_the_broken_copy_the_relinked_trees_and_the_removed_copies(self):
        self.assertEqual(A.repaired_line("/r", "/r.broken-1", [], []), "clone repair: /r re-cloned and swapped in; the broken copy is /r.broken-1")
        self.assertEqual(A.repaired_line("/r", "/r.broken-1", ["/t1", "/t2"], ["/x/r.broken-0"]),
                         "clone repair: /r re-cloned and swapped in; the broken copy is /r.broken-1; 2 worktree(s) re-linked; removed r.broken-0")


class SelfCiPureTest(unittest.TestCase):
    @staticmethod
    def run_of(number, conclusion, sha, created="2026-12-23T00:00:00Z"):
        return {"number": number, "status": "completed" if conclusion else "queued", "conclusion": conclusion, "headSha": sha * 12, "createdAt": created,
                "updatedAt": created}

    def test_red_problem_is_wrong_only_past_its_bound(self):
        runs = [self.run_of(5, "failure", "a", "2026-12-23T00:00:00Z"), self.run_of(4, "success", "b")]
        began = A.iso_epoch("2026-12-23T00:00:00Z")
        words, age = A.red_problem(runs, began + 100, 3600)
        self.assertEqual((words, age), (None, 100))
        words, age = A.red_problem(runs, began + 7200, 3600, "why")
        self.assertIn("has been red on main for", words)
        self.assertIn("-- why; fix the test, never rerun it", words)
        self.assertEqual(age, 7200)

    def test_unpinned_problem_waits_for_its_bound_and_needs_a_pin(self):
        green, pinned = self.run_of(9, "success", "a"), self.run_of(8, "success", "b")
        done = A.iso_epoch("2026-12-23T00:00:00Z")
        self.assertIsNone(A.unpinned_problem([green, pinned], "b" * 12, done + 10, 600))
        line = A.unpinned_problem([green, pinned], "b" * 12, done + 700, 600)
        self.assertIn("has not followed the green run #9", line)
        self.assertIsNone(A.unpinned_problem([green, pinned], None, done + 700, 600))

    def test_undecided_problem_counts_the_leading_runs_that_decided_nothing(self):
        queued, success = self.run_of(9, None, "a"), self.run_of(8, "success", "b")
        began = A.iso_epoch("2026-12-23T00:00:00Z")
        self.assertIsNone(A.undecided_problem([queued, success], began + 10, 600))
        self.assertIn("CI is stuck or queued", A.undecided_problem([queued, success], began + 700, 600))
        self.assertIsNone(A.undecided_problem([success], began + 7000, 600))

    def test_other_problems_judges_each_face_by_its_own_bound(self):
        queued, green = self.run_of(9, None, "a"), self.run_of(8, "success", "b")
        began = A.iso_epoch("2026-12-23T00:00:00Z")
        limits = A.WaLimits(red_max=1, unpinned_max=10 ** 9, undecided_max=600)
        self.assertEqual(len(A.other_problems([queued, green], "b" * 12, began + 700, limits)), 1)
        self.assertEqual(A.other_problems([queued, green], "b" * 12, began + 10, limits), [])

    def test_listing_lacks_pin_only_when_both_are_read_and_no_run_names_the_pin(self):
        runs = [self.run_of(1, "success", "a")]
        self.assertTrue(A.listing_lacks_pin(runs, "b" * 12))
        self.assertFalse(A.listing_lacks_pin(runs, "a" * 12))
        self.assertFalse(A.listing_lacks_pin(runs, None))
        self.assertFalse(A.listing_lacks_pin([], "b" * 12))
        self.assertFalse(A.listing_lacks_pin(None, "b" * 12))


class RedFixReadPureTest(unittest.TestCase):
    def test_blobs_of_reads_each_requested_blob_in_order_and_skips_missing_and_non_blobs(self):
        buf = (b"abc blob 5\nhello\n" + b"abc:missing missing\n" + b"abc:dir tree 3\nxyz\n" + b"abc blob 2\n\xff\xfe\n")
        got = A.blobs_of(["a.txt", "gone", "dir", "b.bin"], buf)
        self.assertEqual(got, {"a.txt": "hello", "b.bin": "\ufffd\ufffd"})
        self.assertEqual(A.blobs_of(["a"], b""), {})  # no answer at all: nothing, never an error

    def test_names_workflow_by_its_name_line_or_its_file_name(self):
        self.assertTrue(A.names_workflow(".github/workflows/ci.yml", "name: 'Main Pipeline'\non: push\n", "Main Pipeline"))
        self.assertTrue(A.names_workflow(".github/workflows/tests.yml", "on: push\n", "tests.yml"))
        self.assertFalse(A.names_workflow(".github/workflows/ci.yml", "name: Other\n", "Main Pipeline"))
        self.assertFalse(A.names_workflow(".github/workflows/ci.yml", "", "Main Pipeline"))
        self.assertFalse(A.names_workflow(".github/workflows/ci.yml", "jobs:\n  name: Main Pipeline\n", "Main Pipeline"))  # only a top-level name

    def test_read_files_keeps_the_wanted_files_the_commit_holds_unless_huge(self):
        want = [("a", False), (None, True), ("b", True), ("big", False), ("empty", False)]
        bodies = {"a": "A", "big": "x" * 400_000, "empty": "", "other": "O"}
        self.assertEqual(A.read_files(want, bodies), [("a", "A", False)])


if __name__ == "__main__":
    unittest.main()
