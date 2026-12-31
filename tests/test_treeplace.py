"""WHERE AGENTCTL'S LANE TREES GO (the owner, 2026-12-06): the owner's, a red fixer's, a blame probe's and a revert's
worktree go to <projects>/wt/<clone>-wt-<name> on the no-log volume (`wt` a symlink to <volume>/worktrees), else beside
the clone as before; git lists them by their REAL path, so every comparison of a path git gave with one an agent used
goes through realpath (treeplace.same_place) and the volume's real paths are allowed (allowedpaths)."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                          capture_output=True, text=True).stdout


class VolumeCase(unittest.TestCase):
    """A home with ~/projects/movies (a clone with origin/main) and a volume directory of its own."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.realpath(self.tmp.name)
        self.volume = os.path.join(self.home, "volume")
        self.projects = os.path.join(self.home, "projects")
        self.clone = os.path.join(self.projects, "movies")
        os.makedirs(self.clone)
        subprocess.run(["git", "init", "-q", "-b", "main", self.clone], check=True)
        git(self.clone, "commit", "-q", "--allow-empty", "-m", "base")
        git(self.clone, "update-ref", "refs/remotes/origin/main", "HEAD")
        saved = {k: os.environ.get(k) for k in ("HOME", "AGENTCTL_WT_VOLUME")}
        os.environ.update(HOME=self.home, AGENTCTL_WT_VOLUME=self.volume)
        self.addCleanup(lambda: [os.environ.__setitem__(k, v) if v is not None else os.environ.pop(k, None) for k, v in saved.items()])

    def mount(self):
        os.makedirs(self.volume)


class LaneTreeTest(unittest.TestCase):
    def test_under_wt_when_the_volume_is_usable_and_the_clone_sits_in_projects(self):
        self.assertEqual(A.lane_tree("/h/projects/movies", "wt-owner-x", "/h/projects", True), "/h/projects/wt/movies-wt-owner-x")

    def test_the_sibling_without_the_volume_or_for_a_clone_elsewhere(self):
        self.assertEqual(A.lane_tree("/h/projects/movies", "wt-owner-x", "/h/projects", False), "/h/projects/movies-wt-owner-x")
        self.assertEqual(A.lane_tree("/srv/movies", "wt-owner-x", "/h/projects", True), "/srv/movies-wt-owner-x")

    def test_a_real_path_on_the_volume_is_also_spelled_through_the_links(self):
        got = A.link_spellings("/V/worktrees/movies-x/a/b", "/h/projects", "/h", "/V")
        self.assertEqual(got, {"/h/projects/wt/movies-x/a/b"})
        self.assertEqual(A.link_spellings("/V/bin-wt/n", "/h/projects", "/h", "/V"), {"/h/bin-wt/n"})
        self.assertEqual(A.link_spellings("/elsewhere/x", "/h/projects", "/h", "/V"), set())


class TreePathTest(VolumeCase):
    def test_without_the_volume_the_old_sibling_and_no_link(self):
        self.assertEqual(A.tree_path(self.clone, "wt-owner-x"), f"{self.clone}-wt-owner-x")
        self.assertFalse(os.path.lexists(os.path.join(self.projects, "wt")))

    def test_with_the_volume_the_real_path_and_both_links_made_once(self):
        self.mount()
        want = os.path.join(self.volume, "worktrees", "movies-wt-owner-x")
        self.assertEqual(A.tree_path(self.clone, "wt-owner-x"), want)
        self.assertEqual(A.tree_path(self.clone, "wt-owner-x"), want, "idempotent")
        self.assertEqual(os.readlink(os.path.join(self.projects, "wt")), os.path.join(self.volume, "worktrees"))
        self.assertEqual(os.readlink(os.path.join(self.home, "bin-wt")), os.path.join(self.volume, "bin-wt"))

    def test_a_real_directory_at_wt_is_left_alone_and_its_trees_stay_there(self):
        self.mount()
        os.makedirs(os.path.join(self.projects, "wt"))
        self.assertEqual(A.tree_path(self.clone, "wt-owner-x"), os.path.join(self.projects, "wt", "movies-wt-owner-x"))
        self.assertFalse(os.path.islink(os.path.join(self.projects, "wt")))

    def test_git_lists_the_tree_by_the_path_tree_path_returned_and_the_link_spelling_is_the_same_place(self):
        self.mount()
        wt = A.tree_path(self.clone, "wt-owner-x")
        git(self.clone, "worktree", "add", "-q", "-b", "owner-x", wt, "origin/main")
        listed = [w["worktree"] for w in A.worktrees(self.clone)]
        self.assertIn(wt, listed, "the volume's real path is allowed, not dropped as outside the roots")
        through_link = os.path.join(self.projects, "wt", "movies-wt-owner-x")
        self.assertNotEqual(through_link, wt)
        self.assertTrue(A.same_place(through_link, wt))
        self.assertFalse(A.same_place(through_link, self.clone))

    def test_fresh_worktree_goes_on_the_volume(self):
        self.mount()
        wt, why = A.fresh_worktree(self.clone, "red", 7)
        self.assertIsNone(why)
        self.assertEqual(wt, os.path.join(self.volume, "worktrees", "movies-wt-red-7"))
        self.assertTrue(os.path.isdir(wt))
        self.assertEqual(A.main_clone(wt), self.clone)

    def test_a_gone_tree_on_the_volume_still_names_its_clone(self):
        self.mount()
        gone = A.tree_path(self.clone, "wt-red-9")
        self.assertFalse(os.path.exists(gone))
        self.assertEqual(A.main_clone(gone), self.clone)


class AllowedPathsTest(unittest.TestCase):
    def test_the_volume_trees_and_bin_wt_links_are_allowed(self):
        for path in ("/Volumes/kinowo-cache/worktrees/movies-x", "/Volumes/kinowo-cache/bin-wt/n",
                     os.path.join(A.HOME, "bin-wt", "n"), os.path.join(A.HOME, "bin-wt-old")):
            self.assertTrue(A.allowed_path(path), path)
        self.assertTrue(A.under_bin("/Volumes/kinowo-cache/bin-wt/n"))
        self.assertFalse(A.allowed_path("/Volumes/other/worktrees/x"))


class SessionFormsTest(VolumeCase):
    def test_a_transcript_naming_the_link_spelling_claims_the_tree_git_lists_by_its_real_path(self):
        self.mount()
        wt = A.tree_path(self.clone, "wt-owner-x")
        os.makedirs(wt)
        with mock.patch.object(A, "HOME", self.home):
            forms = A._worktree_forms([wt])
        self.assertIn(os.path.join(self.projects, "wt", "movies-wt-owner-x"), forms[wt])


class OwnerRelocationTest(VolumeCase):
    """An owner tree recorded before the volume existed moves onto it when it is safe (2026-12-31: two such trees under
    ~/projects fed fseventsd with their sbt target/ churn, the recorded path winning forever)."""

    def old_tree(self):
        old = os.path.join(self.projects, "movies-wt-owner-x")
        git(self.clone, "worktree", "add", "-q", "-b", "owner-x", old, "origin/main")
        git(self.clone, "worktree", "lock", old)
        return old

    def test_the_decision_is_pure_over_the_four_facts(self):
        for args, want in ((("/p/a", "/v/a", [], True, False, True), True), (("/p/a", "/v/a", ["/p/a/target"], True, False, True), False),
                           (("/p/a", "/v/a", ["/p/b"], True, False, True), True), (("/p/a", "/v/a", [], False, False, True), False),
                           (("/p/a", "/v/a", [], True, True, True), False), (("/p/a", "/p/a", [], True, False, True), False), (("/p/a", "/v/a", [], True, False, False), False)):
            self.assertEqual(A.should_relocate(*args), want, args)

    def test_a_clean_idle_recorded_tree_moves_onto_the_volume_and_stays_locked(self):
        old = self.old_tree()
        self.mount()
        got = A.owner_worktree(self.clone, "x", {"worktree": old}, [])
        self.assertEqual(got, os.path.join(self.volume, "worktrees", "movies-wt-owner-x"))
        self.assertFalse(os.path.exists(old))
        listed = {w["worktree"]: w for w in A.worktrees(self.clone)}
        self.assertIn("locked", listed[got])

    def test_a_process_in_the_tree_or_a_dirty_tree_or_no_volume_leaves_it_to_a_later_pass(self):
        old = self.old_tree()
        self.assertEqual(A.owner_worktree(self.clone, "x", {"worktree": old}, []), old, "no volume")
        self.mount()
        self.assertEqual(A.owner_worktree(self.clone, "x", {"worktree": old}, [os.path.join(old, "target")]), old)
        with open(os.path.join(old, "dirty.txt"), "w") as f:
            f.write("wip")
        self.assertEqual(A.owner_worktree(self.clone, "x", {"worktree": old}, []), old)
        os.unlink(os.path.join(old, "dirty.txt"))
        self.assertNotEqual(A.owner_worktree(self.clone, "x", {"worktree": old}, []), old, "the later pass moves it")


if __name__ == "__main__":
    unittest.main()
