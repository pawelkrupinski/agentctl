"""The server clone's placement and repair edges the heal tests do not reach: an empty or foreign directory where the clone
goes, no remote to clone from, one broken copy kept, a worktree whose admin directory does not read, a repair already
running. A real temp directory and a real source repository (tests/test_clone_heal.py's)."""
import os, sys, tempfile, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from fake_probes import registry  # noqa: E402
from test_clone_heal import make_source  # noqa: E402


class ClonePlacesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.src = make_source(self.root)
        self.repo = os.path.join(self.root, "var", "movies")
        self.saved_env = dict(os.environ)
        os.environ["AGENTCTL_MOVIES_REMOTE"] = self.src
        self.ran_at: dict[str, float] = {}
        self.store = A.Store(path=os.path.join(self.root, "store.db"), clock=A.epoch_now)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.saved_env)

    def ensure(self):
        return A.ensure_server_clone(self.repo, self.store, registry(A), self.ran_at, inbox=case_context().inbox)

    def aside(self):
        return [p for p in os.listdir(os.path.dirname(self.repo)) if ".broken-" in p]

    def test_an_empty_directory_where_the_clone_goes_is_replaced_and_nothing_is_kept_aside(self):
        os.makedirs(self.repo)
        self.ensure()
        self.assertTrue(A.clone_verify(self.repo)[0])
        self.assertEqual(self.aside(), [])

    def test_a_directory_that_is_no_clone_is_kept_aside_never_overwritten(self):
        os.makedirs(self.repo)
        with open(os.path.join(self.repo, "mine.txt"), "w") as f:
            f.write("keep\n")
        self.ensure()
        self.assertTrue(A.clone_verify(self.repo)[0])
        [kept] = self.aside()
        with open(os.path.join(os.path.dirname(self.repo), kept, "mine.txt")) as f:
            self.assertEqual(f.read(), "keep\n")

    def test_no_clone_and_no_remote_says_so(self):
        del os.environ["AGENTCTL_MOVIES_REMOTE"]
        with self.assertRaises(SystemExit) as raised:
            self.ensure()
        self.assertEqual(str(raised.exception), f"agentctl tick: no clone at {self.repo} and no $AGENTCTL_MOVIES_REMOTE to clone it from")
        self.assertFalse(os.path.exists(self.repo))

    def test_a_repair_without_a_remote_refuses_and_lets_the_next_repair_run(self):
        self.ensure()
        del os.environ["AGENTCTL_MOVIES_REMOTE"]
        with self.assertRaises(SystemExit) as raised:
            A.repair_clone(self.repo, "why", self.store, registry(A), self.ran_at, inbox=case_context().inbox)
        self.assertEqual(str(raised.exception), f"agentctl: cannot repair {self.repo}: no $AGENTCTL_MOVIES_REMOTE")
        self.assertTrue(A._clone_repairing.acquire(blocking=False), "the repair lock was released")
        A._clone_repairing.release()

    def test_a_repair_that_finds_another_running_does_nothing(self):
        self.ensure()
        self.assertTrue(A._clone_repairing.acquire(blocking=False))
        try:
            self.assertIsNone(A.repair_clone(self.repo, "why", self.store, registry(A), self.ran_at, inbox=case_context().inbox))
        finally:
            A._clone_repairing.release()
        self.assertEqual(self.ran_at, {})
        self.assertEqual(self.aside(), [])

    def test_prune_broken_keeps_the_one_named_and_returns_what_it_removed(self):
        old, new = f"{self.repo}.broken-1", f"{self.repo}.broken-2"
        for path in (old, new):
            os.makedirs(os.path.join(path, "d"))
        self.assertEqual(A.prune_broken(self.repo, new), [old])
        self.assertEqual((os.path.exists(old), os.path.exists(new)), (False, True))
        self.assertEqual(A.prune_broken(self.repo, new), [])

    def test_a_worktree_whose_admin_directory_does_not_read_is_left_out_of_the_relink(self):
        self.ensure()
        broken = f"{self.repo}.broken-x"
        admin = os.path.join(broken, ".git", "worktrees", "ghost")
        os.makedirs(admin)
        with open(os.path.join(admin, "gitdir"), "w") as f:
            f.write(os.path.join(self.root, "nowhere", ".git") + "\n")  # HEAD missing: unreadable
        self.assertEqual(A.relink_worktrees(self.repo, broken), [])
        with open(os.path.join(admin, "HEAD"), "w") as f:
            f.write("ref: refs/heads/main\n")  # readable now, but its tree's .git file is not there
        self.assertEqual(A.relink_worktrees(self.repo, broken), [])

    def test_the_probe_of_a_missing_clone_says_where(self):
        self.assertEqual(A.probe_clone_health({"repo": self.repo}), (False, f"no clone at {self.repo}"))


if __name__ == "__main__":
    unittest.main()
