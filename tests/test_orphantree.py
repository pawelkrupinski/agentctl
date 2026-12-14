"""candidate_tree: the movies pre-push hook's throwaway `<tmp>/tree` is nobody's work (a SIGKILLed one was escalated as an
UNLANDED ORPHAN, 2026-12-14); a lane's worktree, detached or not, still is."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from agentctl.orphantree import candidate_tree, tool_check_tree  # noqa: E402


class OrphanTreeTest(unittest.TestCase):
    def tree(self, *parts):
        p = os.path.join(self.root, *parts)
        os.makedirs(p)
        return p

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="agentctl-orphantree-")

    def test_a_hook_tree_with_its_marker_is_no_candidate(self):
        p = self.tree("hook", "tree")
        open(os.path.join(self.root, "hook", "owner.pid"), "w").write("1")
        self.assertFalse(candidate_tree(p, {"detached": True}, "/nowhere"))

    def test_an_older_hook_tree_in_a_tmp_dir_is_no_candidate(self):
        p = self.tree("tmp.Dy7gWWGJdV", "tree")
        self.assertFalse(candidate_tree(p, {"detached": True}, "/nowhere"))

    def test_a_lane_worktree_and_a_detached_non_tool_tree_still_are(self):
        lane = self.tree("movies-wt-lane")
        other = self.tree("lane2", "tree")  # detached, named tree, but no marker and no tmp.* parent
        detached_lane = self.tree("movies-wt-lane3")
        self.assertTrue(candidate_tree(lane, {"branch": "refs/heads/lane"}, "/nowhere"))
        self.assertTrue(candidate_tree(other, {"detached": True}, "/nowhere"))
        self.assertTrue(candidate_tree(detached_lane, {"detached": True}, "/nowhere"))
        self.assertFalse(tool_check_tree(self.tree("tmp.x", "other"), {"detached": True}, True))
        self.assertFalse(tool_check_tree(self.tree("tmp.y", "tree"), {"branch": "b"}, True))  # on a branch: somebody's


if __name__ == "__main__":
    unittest.main()
