"""WHERE THE PRE-PUSH TREE GOES, AND WHICH LEFTOVERS ARE DEAD (the owner, 2026-12-06): every landing builds a full
checkout under $TMPDIR/agentctl-prepush.*/tree; the laptop's file events swamped fseventsd (CPU 137-184%, 19 GB), so
the trees go to /Volumes/kinowo-cache (FSEvents logging off) when it is mounted and writable, and several stale
`prunable` ones sat in `git worktree list`. The choice and the sweep's decision are pure; the sweep drops what is dead."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from fake_runner import FakeRunner  # noqa: E402

TMP = "/var/folders/x/T"
VOLUME_BASE = "/Volumes/kinowo-cache/agentctl-prepush"


class PrepushBaseTest(unittest.TestCase):
    def test_the_volume_when_it_is_mounted_and_writable(self):
        self.assertEqual(A.prepush_base("", True, True, TMP), VOLUME_BASE)

    def test_the_temp_directory_when_the_volume_is_missing_or_not_writable(self):
        self.assertEqual(A.prepush_base("", False, False, TMP), TMP, "not mounted")
        self.assertEqual(A.prepush_base("", True, False, TMP), TMP, "mounted read-only")
        self.assertEqual(A.prepush_base("", False, True, TMP), TMP, "a writable directory that is no mount (the volume's path left behind)")

    def test_the_configured_directory_wins_whatever_the_volume_says(self):
        for mounted, writable in ((True, True), (False, False)):
            self.assertEqual(A.prepush_base("/elsewhere/trees", mounted, writable, TMP), "/elsewhere/trees")

    def test_the_cli_prints_the_configured_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "devtools", "prepushdir.py"), "/tmp"], capture_output=True,
                                 text=True, env=dict(os.environ, AGENTCTL_PREPUSH_DIR=os.path.join(tmp, "trees")))
            self.assertEqual(out.stdout.strip(), os.path.join(tmp, "trees"), out.stderr)


class StaleTreesTest(unittest.TestCase):
    def test_a_tree_is_dead_when_its_hook_is_and_alive_while_it_runs(self):
        trees = [A.PrepushTree("/t/live", 100, 5.0), A.PrepushTree("/t/dead", 200, 5.0)]
        self.assertEqual(A.stale_trees(trees, lambda pid: pid == 100), ["/t/dead"])

    def test_a_tree_with_no_owner_file_waits_for_the_old_age_limit(self):
        trees = [A.PrepushTree("/t/young", None, A.NO_OWNER_MAX_AGE - 1), A.PrepushTree("/t/old", None, A.NO_OWNER_MAX_AGE + 1)]
        self.assertEqual(A.stale_trees(trees, lambda pid: True), ["/t/old"])

    def test_an_old_tree_whose_hook_still_runs_is_kept(self):
        self.assertEqual(A.stale_trees([A.PrepushTree("/t/slow", 100, 3 * A.NO_OWNER_MAX_AGE)], lambda pid: True), [])


class SweepPrepushTreesTest(unittest.TestCase):
    def tree(self, base, name, owner):
        path = os.path.join(base, f"agentctl-prepush.{name}")
        os.makedirs(os.path.join(path, "tree"))
        if owner is not None:
            with open(os.path.join(path, "owner.pid"), "w") as f:
                f.write(str(owner))
        return path

    def test_dead_trees_are_unregistered_and_removed_live_and_foreign_ones_stay_and_git_prunes_once(self):
        calls = []
        runner = FakeRunner(run=lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, "base")
            live, dead = self.tree(base, "live", 100), self.tree(base, "dead", 200)
            other = os.path.join(base, "something-else")
            os.makedirs(other)
            n = A.sweep_prepush_trees([base, os.path.join(tmp, "not-there")], "/the/repo", runner, A.epoch_now(), alive=lambda pid: pid == 100)
            self.assertEqual((n, os.path.isdir(live), os.path.isdir(dead), os.path.isdir(other)), (1, True, False, True))
        self.assertEqual(calls[0], ["git", "-C", "/the/repo", "worktree", "remove", "--force", os.path.join(dead, "tree")])
        self.assertNotIn(["git", "-C", "/the/repo", "worktree", "prune"], calls, "a bare prune drops every tree of an unmounted volume")

    def test_a_real_checkout_of_a_dead_hook_leaves_no_registration_behind(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

        def git(*args, cwd):
            return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=env).stdout
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = os.path.join(tmp, "repo"), os.path.join(tmp, "base")
            git("init", "-q", repo, cwd=tmp)
            git("commit", "-q", "--allow-empty", "-m", "base", cwd=repo)
            dead = self.tree(base, "gone", 4242)
            os.rmdir(os.path.join(dead, "tree"))
            git("worktree", "add", "-q", "--detach", os.path.join(dead, "tree"), "HEAD", cwd=repo)
            self.assertIn("agentctl-prepush.gone", git("worktree", "list", cwd=repo))
            runner = A.ProcessRunner()
            self.assertEqual(A.sweep_prepush_trees([base], repo, runner, A.epoch_now(), alive=lambda pid: False), 1)
            self.assertNotIn("agentctl-prepush", git("worktree", "list", cwd=repo))
            self.assertFalse(os.path.exists(dead))

    def test_a_registration_whose_directory_was_removed_by_hand_is_removed_and_a_lane_tree_on_an_absent_volume_is_kept(self):
        porcelain = ("worktree /v/agentctl-prepush/agentctl-prepush.abc/tree\nHEAD 1\ndetached\nprunable gone\n\n"
                     "worktree /Volumes/kinowo-cache/bin-wt/lane\nHEAD 2\nbranch refs/heads/x\nprunable gone\n\n"
                     "worktree /v/agentctl-prepush/agentctl-prepush.live/tree\nHEAD 3\ndetached\n")
        self.assertEqual(A.prunable_prepush_paths(porcelain), ["/v/agentctl-prepush/agentctl-prepush.abc/tree"])
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, porcelain if "list" in argv else "", "")
        self.assertEqual(A.sweep_prepush_trees([], "/the/repo", FakeRunner(run=run), A.epoch_now()), 0)
        removed = [c[-1] for c in calls if "remove" in c]
        self.assertEqual(removed, ["/v/agentctl-prepush/agentctl-prepush.abc/tree"])

    def test_an_owner_pid_that_is_no_pid_is_no_owner(self):
        self.assertTrue(A.is_stale(A.PrepushTree("p", 0, A.NO_OWNER_MAX_AGE + 1), lambda pid: True))


if __name__ == "__main__":
    unittest.main()
