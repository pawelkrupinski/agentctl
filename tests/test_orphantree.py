"""candidate_tree: the movies pre-push hook's throwaway `<tmp>/tree` is nobody's work (a SIGKILLed one was escalated as an
UNLANDED ORPHAN, 2026-12-14); a lane's worktree, detached or not, still is."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# The module under test comes through the suite's one view (test_agentctl imports tests/harness first: HOME, PATH, config,
# temp dir). Importing `agentctl` here first loaded the package outside that harness and left every later test of the same
# worker without its hermetic setup (the owner wrapper's turn never ended, 2026-12-14).
from test_agentctl import A  # noqa: E402

candidate_tree, tool_check_tree = A.candidate_tree, A.tool_check_tree


class OrphanTreeTest(unittest.TestCase):
    def tree(self, *parts):
        p = os.path.join(self.root, *parts)
        os.makedirs(p)
        return p

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="agentctl-orphantree-")

    def test_a_hook_tree_in_its_tmp_dir_is_no_candidate(self):
        p = self.tree("tmp.Dy7gWWGJdV", "tree")
        self.assertFalse(candidate_tree(p, {"detached": True}, "/nowhere"))

    def test_a_lane_worktree_and_a_detached_non_tool_tree_still_are(self):
        lane = self.tree("movies-wt-lane")
        other = self.tree("lane2", "tree")  # detached, named tree, but no tmp.* parent
        detached_lane = self.tree("movies-wt-lane3")
        self.assertTrue(candidate_tree(lane, {"branch": "refs/heads/lane"}, "/nowhere"))
        self.assertTrue(candidate_tree(other, {"detached": True}, "/nowhere"))
        self.assertTrue(candidate_tree(detached_lane, {"detached": True}, "/nowhere"))
        self.assertFalse(tool_check_tree(self.tree("tmp.x", "other"), {"detached": True}))
        self.assertFalse(tool_check_tree(self.tree("tmp.y", "tree"), {"branch": "b"}))  # on a branch: somebody's


if __name__ == "__main__":
    unittest.main()
