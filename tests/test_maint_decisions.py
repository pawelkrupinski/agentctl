"""THE ORPHAN AND SPOTLIGHT PASSES' DECISIONS, plain: the pure functions maint.py splits out of its file and process work (no
fakes), and the maintfiles leaf over a real temporary tree and real child processes."""
import argparse
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)
from agentctl import maint, maintfiles  # noqa: E402


def owner(**more):
    return {"alive": True, "kind": "red", "key": "k", "owner": "o", "started": "s", "pid": 7, "path": "/o/1.json", **more}


class OwnerVerdictTest(unittest.TestCase):
    ALWAYS = staticmethod(lambda cwd: True)
    NEVER = staticmethod(lambda cwd: False)

    def test_a_dead_owner_is_a_stray_whose_record_goes_only_with_kill(self):
        for kill in (True, False):
            row, remove, terminate = maint.owner_verdict(owner(alive=False), None, kill, self.ALWAYS)
            self.assertEqual(("owner", 7, "process gone, record left", "red k (o, since s)"), row)
            self.assertEqual((kill, False), (remove, terminate))

    def test_a_live_owner_on_old_code_is_a_stray_terminated_only_with_kill_and_a_pid(self):
        rec = owner(code="aaaa1111bbbb")
        row, remove, terminate = maint.owner_verdict(rec, "cccc2222dddd", True, self.ALWAYS)
        self.assertIn("running old code (aaaa1111, now cccc2222)", row[2])
        self.assertEqual((False, True), (remove, terminate))
        self.assertEqual((False, False), maint.owner_verdict(rec, "cccc2222dddd", False, self.ALWAYS)[1:])
        self.assertEqual((False, False), maint.owner_verdict(owner(code="aaaa1111bbbb", pid=None), "cccc2222dddd", True, self.ALWAYS)[1:])

    def test_a_live_owner_on_the_current_code_in_a_present_directory_is_no_stray(self):
        self.assertEqual((None, False, False), maint.owner_verdict(owner(code="x", cwd="/here"), "x", True, self.ALWAYS))

    def test_a_gone_cwd_is_a_reason_and_is_asked_only_of_a_cwd_the_record_names(self):
        asked = []

        def cwd_exists(path):
            asked.append(path)
            return False
        self.assertEqual(["cwd gone: /gone"], maint.stale_owner_reasons(owner(cwd="/gone"), None, cwd_exists))
        self.assertEqual([], maint.stale_owner_reasons(owner(), None, cwd_exists))
        self.assertEqual(["/gone"], asked)

    def test_dead_records_and_strays_are_picked_out(self):
        self.assertEqual([{"alive": False}], maint.dead_owner_records([{"alive": True}, {"alive": False}]))
        self.assertEqual([("a",)], maint.strays([None, ("a",), ()]))

    def test_the_scheduled_reaper_keeps_a_dead_owners_rows_and_never_kills_the_live(self):
        rows = [("owner", 1, "process gone, record left", "x"), ("owner", 2, "running old code", "y")]
        self.assertEqual(rows[:1], maint.safe_owner_rows(rows))
        for safe, kill, reaping, flag in ((True, True, True, False), (True, False, False, False), (False, True, False, True)):
            a = argparse.Namespace(safe=safe, kill=kill)
            self.assertEqual(reaping, maint.reaping_dead_owners(a))
            self.assertEqual(flag, bool(maint.owner_kill_flag(a)))
        self.assertFalse(maint.reaping_dead_owners(argparse.Namespace(kill=True)))


class OrphanLinesTest(unittest.TestCase):
    def test_kills_are_listed_for_kill_only(self):
        found = [("fixture", 1, "1:00", "w", "x")]
        self.assertEqual(found, maint.kill_targets(True, found))
        self.assertEqual([], maint.kill_targets(False, found))

    def test_a_killed_orphan_line_says_how_it_ended_and_its_children(self):
        self.assertEqual("killed sbt pid 5 (SIGTERM)", maint.killed_line("sbt", 5, "SIGTERM", []))
        self.assertEqual("sbt pid 5 was gone (+children ['6'])", maint.killed_line("sbt", 5, None, ["6"]))

    def test_only_an_sbt_server_running_java_is_thread_dumped(self):
        procs = [(5, 1, "1:00", "java -jar sbt-launch.jar"), (6, 1, "1:00", "bash sbt")]
        self.assertTrue(maint.is_java_sbt("sbt", 5, procs))
        self.assertFalse(maint.is_java_sbt("sbt", 6, procs))
        self.assertFalse(maint.is_java_sbt("fixture", 5, procs))
        self.assertFalse(maint.is_java_sbt("sbt", 9, procs))

    def test_nothing_found_is_no_orphans_at_all(self):
        self.assertTrue(maint.nothing_found([], []))
        self.assertFalse(maint.nothing_found([1], []))
        self.assertFalse(maint.nothing_found([], [1]))


class SpotlightDecisionsTest(unittest.TestCase):
    def test_worktrees_are_the_paths_of_the_porcelain_list(self):
        self.assertEqual(["/a", "/b c"], maint.worktree_paths("worktree /a\nHEAD abc\nbare\n\nworktree /b c\n"))

    def test_marking_waits_for_a_tree_nothing_runs_in_and_asks_the_cwds_only_when_something_lacks_a_marker(self):
        asked = []

        def busy():
            asked.append(1)
            return ["/elsewhere"]
        self.assertFalse(maint.marking_due([], "/w", busy))
        self.assertEqual([], asked)
        self.assertTrue(maint.marking_due(["/w"], "/w", busy))
        self.assertFalse(maint.marking_due(["/w"], "/w", lambda: ["/w/sub"]))

    def test_the_repos_are_the_ones_named_else_every_repo(self):
        self.assertEqual(["/r"], maint.repos_to_mark(["/r"]))
        self.assertEqual([], maint.repos_to_mark([]))
        self.assertEqual(maint.REPOS, maint.repos_to_mark(None))

    def test_the_cwds_are_read_once_when_first_needed(self):
        calls = []
        busy = maint._once(lambda: calls.append(1) or ["x"])
        self.assertEqual([], calls)
        self.assertEqual(["x"], busy())
        self.assertEqual(["x"], busy())
        self.assertEqual([1], calls)


class MaintFilesTest(unittest.TestCase):
    def test_the_leaf_works_a_real_tree(self):
        with tempfile.TemporaryDirectory() as d:
            gone = os.path.join(d, "gone")
            maintfiles.unlink_quiet(gone)
            path = os.path.join(d, "a.json")
            self.assertTrue(maintfiles.touch(path))
            maintfiles.unlink_quiet(path)
            self.assertFalse(os.path.exists(path))
            self.assertTrue(maintfiles.dir_exists(d))
            self.assertFalse(maintfiles.dir_exists(None))
            self.assertTrue(maintfiles.lacks_marker(d, ".m"))
            self.assertTrue(maintfiles.touch(os.path.join(d, ".m")))
            self.assertFalse(maintfiles.lacks_marker(d, ".m"))
            self.assertFalse(maintfiles.lacks_marker(gone, ".m"))
            self.assertFalse(maintfiles.touch(os.path.join(gone, "x")))

    def test_the_marker_is_listed_once_in_an_exclude_file_made_when_missing(self):
        with tempfile.TemporaryDirectory() as d:
            excl = os.path.join(d, "info", "exclude")
            self.assertTrue(maintfiles.exclude_marker(excl, ".m"))
            self.assertTrue(maintfiles.exclude_marker(excl, ".m"))
            self.assertEqual(".m\n", maintfiles.read_if_present(excl))
            with open(excl, "w") as f:
                f.write("x")
            self.assertTrue(maintfiles.exclude_marker(excl, ".m"))
            self.assertEqual("x\n.m\n", maintfiles.read_if_present(excl))
            self.assertEqual("", maintfiles.read_if_present(os.path.join(d, "none")))
            self.assertFalse(maintfiles.exclude_marker(os.path.join(excl, "below a file"), ".m"))

    def test_the_addition_keeps_lines_apart(self):
        self.assertEqual(".m\n", maintfiles.exclude_addition("", ".m"))
        self.assertEqual("\n.m\n", maintfiles.exclude_addition("x", ".m"))
        self.assertEqual(".m\n", maintfiles.exclude_addition("x\n", ".m"))
        self.assertIsNone(maintfiles.exclude_addition("x\n.m\n", ".m"))

    def test_terminate_stops_a_process_and_says_when_it_is_gone(self):
        child = subprocess.Popen(["sleep", "30"])
        try:
            self.assertTrue(maintfiles.terminate(child.pid))
            child.wait(10)
            self.assertFalse(maintfiles.terminate(child.pid))
        finally:
            child.kill()
            child.wait(10)


if __name__ == "__main__":
    unittest.main()
