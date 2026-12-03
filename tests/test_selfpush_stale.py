"""devtools/selfpush.py refuses a push that undoes main (2026-12-03: agentctl 355251d3, cut from a tree older than its
parent, deleted six modules a sibling lane had landed minutes before and passed every check: only `agentctl land` held a
push to prepush-check's foreign-revert rule, selfpush never ran it). Real temporary repositories: the rule reads git."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_agentctl import A  # noqa: E402,F401 (the harness: HOME, PATH, git config; puts lib on the path)

SELFPUSH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "devtools", "selfpush.py")
spec = importlib.util.spec_from_file_location("selfpush_under_test", SELFPUSH)
assert spec and spec.loader
selfpush = importlib.util.module_from_spec(spec)
spec.loader.exec_module(selfpush)


class Clone:
    """A repository whose `origin/main` ref is main's tip; commits are made on `main` by `land`, on the lane by `lane`."""

    def __init__(self, path: str) -> None:
        self.path = path
        os.makedirs(path)
        self.git("init", "-q", "-b", "main")
        self.write({"batch.py": "batch\n", "doc.md": "doc\n"})
        self.commit("base")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", self.path, "-c", "commit.gpgsign=false", *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, files: dict[str, str], remove: tuple[str, ...] = ()) -> None:
        for name in remove:
            self.git("rm", "-q", name)
        for name, text in files.items():
            with open(os.path.join(self.path, name), "w") as f:
                f.write(text)
        self.git("add", "-A")

    def commit(self, message: str) -> None:
        self.git("commit", "-q", "-m", message)


class StalePushTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.c = Clone(os.path.join(self.tmp.name, "r"))
        self.c.git("tag", "base")
        self.c.write({"checkcmd.py": "the sibling's module\n"})  # the sibling lane's landing
        self.c.commit("sibling lands checkcmd")
        self.c.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def lane_commit(self, message: str, remove: tuple[str, ...] = ()) -> None:
        self.c.write({"own.py": "mine\n"}, remove)
        self.c.commit(message)

    def test_a_lane_that_keeps_the_siblings_module_passes(self):
        self.lane_commit("own change")
        self.assertEqual([], selfpush.stale_problems(self.c.path))

    def test_a_commit_whose_tree_lacks_the_siblings_new_module_is_refused(self):
        self.lane_commit("Remove the batch drift check", remove=("checkcmd.py",))  # the incident: the parent HAS it
        problems = selfpush.stale_problems(self.c.path)
        self.assertEqual(1, len(problems))
        self.assertIn("checkcmd.py", problems[0])

    def test_a_deletion_the_commit_declares_with_retires_passes(self):
        self.lane_commit("Retire checkcmd\n\nRetires: checkcmd.py\nCo-Authored-By: x <x@y>", remove=("checkcmd.py",))
        self.assertEqual([], selfpush.stale_problems(self.c.path))

    def test_a_stale_tree_that_gives_back_the_siblings_edit_is_refused(self):
        self.c.write({"batch.py": "batch, edited by the sibling\n"})
        self.c.commit("sibling edits batch")
        self.c.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.c.write({"batch.py": "batch\n", "own.py": "mine\n"})  # the lane's tree still has the old batch.py
        self.c.commit("own change from a stale tree")
        problems = selfpush.stale_problems(self.c.path)
        self.assertEqual(1, len(problems))
        self.assertIn("batch.py", problems[0])


if __name__ == "__main__":
    unittest.main()
