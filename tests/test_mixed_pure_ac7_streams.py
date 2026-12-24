"""The pure decisions split out of mixed functions in livestream, sbtorphans and redrepos (ac-mixed-7, 2026-12-23)."""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class LiveStreamPureTest(unittest.TestCase):
    def test_state_due_after_the_history_with_frames_a_stale_look_or_nothing_said(self):
        self.assertFalse(A.state_due(False, True, 99.0, None))  # history not sent yet
        self.assertTrue(A.state_due(True, True, 0.0, "said"))  # new frames
        self.assertTrue(A.state_due(True, False, 5.0, "said"))  # looked at 5 s ago
        self.assertTrue(A.state_due(True, False, 0.0, None))  # nothing said yet
        self.assertFalse(A.state_due(True, False, 4.9, "said"))

    def test_outgoing_is_the_frames_else_a_ping_once_silent_long_enough_else_nothing(self):
        self.assertEqual(A.outgoing([b"a", b"b"], 0.0, 15), b"ab")
        self.assertEqual(A.outgoing([], 15.0, 15), b": ping\n\n")
        self.assertIsNone(A.outgoing([], 14.9, 15))

    def test_state_frames_say_a_changed_state_only(self):
        self.assertEqual(A.state_frames(("idle", "why"), ("idle", "why"), 1), [])
        [frame] = A.state_frames(("busy", "why"), ("idle", "why"), "t1")
        self.assertIn(b"event: state", frame)
        self.assertIn(b'"state": "busy"', frame)
        self.assertIn(b'"last_ts": "t1"', frame)

    def test_transcript_mtime_falls_back_to_now(self):
        self.assertEqual(A.transcript_mtime(5.0, 9.0), 5.0)
        self.assertEqual(A.transcript_mtime(None, 9.0), 9.0)
        self.assertEqual(A.transcript_mtime(0, 9.0), 9.0)

    def test_info_fields_keep_the_three_a_stream_tracks(self):
        self.assertEqual(A.info_fields({"stop": "end_turn", "last_ts": "t", "api_error": True, "other": 1}),
                         {"stop": "end_turn", "last_ts": "t", "api_error": True})


class SbtOrphansPureTest(unittest.TestCase):
    def test_tree_paths_names_project_and_bitcashier_directories(self):
        text = f"java {A.HOME}/projects/movies-wt-x/target {A.HOME}/bitcashier/core x /other/projects/y"
        self.assertEqual(A.tree_paths(text), [f"{A.HOME}/projects/movies-wt-x", f"{A.HOME}/bitcashier/core"])

    def test_absent_paths_are_the_missing_ones_sorted(self):
        self.assertEqual(A.absent_paths({"/b": False, "/a": False, "/c": True}), ["/a", "/b"])
        self.assertEqual(A.absent_paths({}), [])

    def test_directory_reasons(self):
        home = A.HOME
        self.assertEqual(A.directory_reasons("/gone", False, False, []), ["cwd gone: /gone"])
        self.assertEqual(A.directory_reasons(f"{home}/projects/x", True, False, []), [f"cwd {home}/projects/x is no longer a git checkout"])
        self.assertEqual(A.directory_reasons("/tmp/x", True, False, []), [])  # not under ~/projects: no checkout needed
        self.assertEqual(A.directory_reasons("", False, False, ["/w1", "/w2"]), ["worktree missing: /w1, /w2"])

    def test_checkout_markers_climb_from_a_subdirectory_to_the_checkout_root(self):
        home = A.HOME
        self.assertEqual(A.checkout_markers(f"{home}/projects/r/jvm"), [f"{home}/projects/r/jvm/.git", f"{home}/projects/r/.git"])
        self.assertEqual(A.checkout_markers(f"{home}/projects/r"), [f"{home}/projects/r/.git"])
        self.assertEqual(A.checkout_markers(f"{home}/projects/r/.worktrees/w/jvm"),
                         [f"{home}/projects/r/.worktrees/w/jvm/.git", f"{home}/projects/r/.worktrees/w/.git"])

    def test_sbt_directory_reasons_in_a_subdirectory_of_a_live_checkout(self):
        home = A.HOME
        live = {f"{home}/projects/r/.worktrees/w/.git"}
        sub = f"{home}/projects/r/.worktrees/w/jvm"
        with mock.patch.object(A, "dir_exists", return_value=True), \
                mock.patch.object(A, "path_exists", side_effect=lambda p: p in live):
            self.assertEqual(A.sbt_directory_reasons(sub, "sbt"), [])  # live worktree: its .git is a FILE two levels up
            self.assertEqual(A.sbt_directory_reasons(f"{home}/projects/r/.worktrees/w", "sbt"), [])
            # a leftover dir of a removed worktree: the main clone above must not vouch for it
            gone = f"{home}/projects/r/.worktrees/old/jvm"
            live.add(f"{home}/projects/r/.git")
            self.assertEqual(A.sbt_directory_reasons(gone, "sbt"), [f"cwd {gone} is no longer a git checkout"])
            # the top-level checkout is unchanged
            self.assertEqual(A.sbt_directory_reasons(f"{home}/projects/r", "sbt"), [])
            self.assertEqual(A.sbt_directory_reasons(f"{home}/projects/nogit", "sbt"),
                             [f"cwd {home}/projects/nogit is no longer a git checkout"])
        with mock.patch.object(A, "dir_exists", return_value=False):
            self.assertEqual(A.sbt_directory_reasons(sub, "sbt"), [f"cwd gone: {sub}"])

    def test_live_cpu_keeps_the_live_servers_and_leaves_a_no_reap_run_alone(self):
        self.assertEqual(A.live_cpu({"1": 5, "2": 6}, {"2"}, "1"), {"2": 6})
        self.assertEqual(A.live_cpu({"1": 5}, set(), "1"), {})
        self.assertIsNone(A.live_cpu({"1": 5}, set(), "0"))
        self.assertEqual(A.live_cpu({"1": 5}, {"1"}, "0"), {"1": 5})

    def test_sbt_candidates_skip_the_callers_own_and_non_sbt_processes(self):
        procs = [(1, 0, "1:00", "java -jar sbt-launch.jar"), (2, 0, "1:00", "vim"), (3, 0, "1:00", "java -jar sbt-launch.jar")]
        got = A.sbt_candidates(procs, {3})
        self.assertEqual([row[0] for row in got], [1])

    def test_live_servers_are_the_jvms_while_reaping(self):
        procs = [(1, 0, "e", "java -jar x"), (2, 0, "e", "sbtn client")]
        self.assertEqual(A.live_servers(procs, True), {"1"})
        self.assertEqual(A.live_servers(procs, False), set())

    def test_orphan_rows_only_for_the_judged_with_reasons(self):
        judged = [((1, 0, "1:00", "java x"), ["cwd gone: /g", "worktree missing: /w"]), ((2, 0, "2:00", "java y"), [])]
        self.assertEqual(A.orphan_rows(judged, {1: "/g"}), [("sbt", 1, "1:00", "cwd gone: /g; worktree missing: /w", "/g: java x")])

    def test_sbtn_clients_and_kept_servers_by_directory(self):
        procs = [(1, 0, "e", "sbtn run"), (2, 0, "e", "sbtn run"), (3, 0, "e", "sbt-warm --keep"), (4, 0, "e", "java")]
        cwds = {1: "/a", 2: "/a", 3: "/k", 4: "/z"}
        self.assertEqual(A.sbtn_clients(procs, cwds), {"/a": [1, 2]})
        self.assertEqual(A.kept_servers(procs, cwds), {"/k"})


class RedReposPureTest(unittest.TestCase):
    def test_families_path_prefers_the_configured_file(self):
        self.assertEqual(A.families_path("/x/f.json"), "/x/f.json")
        self.assertTrue(A.families_path("").endswith("red-families.json"))

    def test_red_jobs_are_the_named_jobs_without_blanks(self):
        self.assertEqual(A.red_jobs({"jobs": ["a", "b"], "job": "c"}), ["a", "b", "c"])
        self.assertEqual(A.red_jobs({"jobs": None, "job": None}), [])
        self.assertEqual(A.red_jobs({}), [])

    def test_repo_family_of_a_watched_repos_entry(self):
        self.assertEqual(A.repo_family({"family": "infra"}), "infra")
        self.assertIsNone(A.repo_family({"family": ""}))
        self.assertIsNone(A.repo_family(None))


class ClonesPureTest(unittest.TestCase):
    def test_suspect_record_needs_a_healing_clone_and_a_corruption_signature(self):
        self.assertEqual(A.suspect_record(True, "fatal: bad object abc"), {"error": "fatal: bad object abc"})
        self.assertEqual(A.suspect_record(True, "x" * 3000 + " bad object")["error"][-10:], "bad object")
        self.assertEqual(len(A.suspect_record(True, "bad object " + "x" * 3000)["error"]), 2000)
        self.assertIsNone(A.suspect_record(False, "fatal: bad object abc"))
        self.assertIsNone(A.suspect_record(True, "could not resolve host"))
        self.assertIsNone(A.suspect_record(True, ""))

    def test_fetch_failure_names_the_exit_code_or_the_unresolved_ref(self):
        self.assertEqual(A.fetch_failure(128, "origin"), "exit 128")
        self.assertEqual(A.fetch_failure(0, "origin"), "exit 0; origin/main does not resolve")


class ServerClonePureTest(unittest.TestCase):
    def test_clone_outcome_returns_the_answer_or_raises_the_failure(self):
        self.assertEqual(A.clone_outcome({"r": "done"}), "done")
        with self.assertRaises(ZeroDivisionError):
            A.clone_outcome({"x": ZeroDivisionError("boom")})

    def test_require_cloned_names_gits_stderr_on_a_failed_exit(self):
        import types
        A.require_cloned("u", types.SimpleNamespace(returncode=0, stderr=""))
        with self.assertRaises(SystemExit) as caught:
            A.require_cloned("u", types.SimpleNamespace(returncode=128, stderr=" fatal: nope \n"))
        self.assertEqual(str(caught.exception), "agentctl tick: git clone u failed: fatal: nope")

    def test_require_verified_says_the_detail_when_not_ok(self):
        A.require_verified("u", True, "")
        with self.assertRaises(SystemExit) as caught:
            A.require_verified("u", False, "disconnected")
        self.assertEqual(str(caught.exception), "agentctl tick: the fresh clone of u does not verify: disconnected")


class BlameWorktreePureTest(unittest.TestCase):
    def test_blocker_reason_says_the_first_that_holds(self):
        self.assertEqual(A.blocker_reason(False, [7], 1, "x"), "it holds commits that are not blame's revert")
        self.assertEqual(A.blocker_reason(True, [7, 8, 9, 10], 1, "x"), "in use by pid [7, 8, 9]")
        self.assertEqual(A.blocker_reason(True, [], 1, ""), "uncommitted changes")  # git status failed: cannot say it is clean
        self.assertEqual(A.blocker_reason(True, [], 0, " M f\n"), "uncommitted changes")
        self.assertIsNone(A.blocker_reason(True, [], 0, "  \n"))

    def test_pids_outside_skips_the_own_ancestry(self):
        self.assertEqual(A.pids_outside([1, 2, 3], {2}), [1, 3])

    def test_submitted_from_the_worktree_among_open_changes(self):
        items = [{"id": "c1", "state": "queued", "data": {"worktree": "/wt/a"}},
                 {"id": "c2", "state": "landed", "data": {"worktree": "/wt/a"}},
                 {"id": "c3", "state": "queued", "data": {"worktree": "/wt/b"}},
                 {"id": "c4", "state": "queued", "data": None}]
        self.assertEqual(A.submitted_from(items, os.path.realpath("/wt/a")), ["c1"])

    def test_cancelled_ids_are_those_that_went_through(self):
        self.assertEqual(A.cancelled_ids([("c1", True), ("c2", False), ("c3", True)]), ["c1", "c3"])


if __name__ == "__main__":
    unittest.main()
