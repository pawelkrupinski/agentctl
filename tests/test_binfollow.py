"""THE LIVE CHECKOUT FOLLOWS GREEN (2026-12-03, the owner's "auto-update on every checkin"): ~/bin fast-forwards by itself to
the newest origin/main commit whose tests.yml run is green -- never a merge, rebase or reset, never a dirty tree or a
branch other than main (an inbox notice, once, instead). The decisions run on the in-memory GitRepo (tests/test_gitrepo.py
holds it to the real one), the runs, the store's memo and the inbox are fakes."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_agentctl import A  # noqa: E402,F401 (the harness: HOME, PATH, git config; puts lib on the path)
from agentctl import binfollow  # noqa: E402
from agentctl.gitrepo import InMemoryGitRepo  # noqa: E402


class Inbox:
    def __init__(self):
        self.lines = []

    def write(self, command, verdict, verdicts, tail, exit_code, **kw):
        self.lines.append(verdict)


class Store:
    def __init__(self):
        self.meta = {}

    def meta_get(self, k, default=None):
        return self.meta.get(k, default)

    def meta_set(self, k, v):
        self.meta[k] = str(v)


def run(sha, conclusion="success", status="completed"):
    return {"headSha": sha, "status": status, "conclusion": conclusion}


class World:
    """The checkout on `main` at a; origin's main is a - b - c, neither fetched yet."""

    def __init__(self):
        self.repo = InMemoryGitRepo()
        self.a = self.repo.commit()
        self.repo.branch("up", self.a)
        self.repo.checkout("up")
        self.b, self.c = self.repo.commit(), self.repo.commit()
        self.repo.checkout("main")
        self.repo.publish(self.b, self.c)
        self.store, self.inbox, self.now, self.ran_at, self.reads = Store(), Inbox(), 1000.0, {}, []
        self.runs = []

    def tick(self):
        def read():
            self.reads.append(1)
            return self.runs
        return binfollow.follow_step(self.repo, read, self.store, self.now, self.ran_at, inbox=self.inbox)


class FollowGreenTest(unittest.TestCase):
    def setUp(self):
        self.w = World()

    def test_a_checkout_behind_a_green_commit_fast_forwards_to_it_and_not_past_it(self):
        w = self.w
        w.runs = [run(w.c, status="in_progress", conclusion=""), run(w.b), run(w.a)]
        lines = w.tick()
        self.assertEqual(w.b, w.repo.resolve("main"), "b is the newest green; c is still running")
        self.assertEqual([f"bin follow: advanced ~/bin {w.a[:9]} -> {w.b[:9]}"], lines)
        self.assertEqual([], w.inbox.lines)

    def test_it_follows_a_master_checkout_too(self):
        w = self.w
        w.repo.branch("master", w.a)
        w.repo.checkout("master")
        w.runs = [run(w.c)]
        w.tick()
        self.assertEqual(w.c, w.repo.resolve("master"))

    def test_a_dirty_tree_is_never_touched_and_the_owner_is_told_once(self):
        w = self.w
        w.runs = [run(w.b)]
        w.repo.edit()
        self.assertEqual([], w.tick())
        self.assertEqual(w.a, w.repo.resolve("main"))
        self.assertEqual(1, len(w.inbox.lines))
        self.assertIn("uncommitted", w.inbox.lines[0])
        w.now += 120
        w.tick()
        self.assertEqual(1, len(w.inbox.lines), "the same hold is told once")

    def test_a_cleaned_tree_then_advances_and_a_later_hold_is_told_again(self):
        w = self.w
        w.runs = [run(w.b)]
        w.repo.edit()
        w.tick()
        w.repo.edited = False
        w.now += 120
        w.tick()
        self.assertEqual(w.b, w.repo.resolve("main"))
        w.repo.edit()
        w.runs = [run(w.c)]
        w.now += 120
        w.tick()
        self.assertEqual(2, len(w.inbox.lines), "the memo was cleared by the advance")

    def test_behind_main_with_no_green_commit_ahead_moves_nothing_and_says_nothing(self):
        w = self.w
        w.runs = [run(w.c, "failure"), run(w.b, status="in_progress", conclusion=""), run(w.a)]
        self.assertEqual([], w.tick())
        self.assertEqual(w.a, w.repo.resolve("main"))
        self.assertEqual([], w.inbox.lines)
        w.now += 120
        w.runs = []
        self.assertEqual([], w.tick())
        self.assertEqual([], w.inbox.lines)

    def test_a_checkout_that_diverged_from_the_green_commit_is_not_merged_and_is_reported(self):
        w = self.w
        own = w.repo.commit()
        w.runs = [run(w.b)]
        self.assertEqual([], w.tick())
        self.assertEqual(own, w.repo.resolve("main"))
        self.assertIn("diverged", w.inbox.lines[0])

    def test_a_checkout_ahead_of_the_green_commit_is_left_alone_quietly(self):
        w = self.w
        w.repo.fetch()
        w.repo.branch("main", w.c)
        w.runs = [run(w.b)]
        self.assertEqual([], w.tick())
        self.assertEqual(w.c, w.repo.resolve("main"))
        self.assertEqual([], w.inbox.lines)

    def test_a_branch_that_is_not_main_is_never_moved_and_is_reported(self):
        w = self.w
        w.repo.branch("feature", w.a)
        w.repo.checkout("feature")
        w.runs = [run(w.b)]
        self.assertEqual([], w.tick())
        self.assertEqual(w.a, w.repo.resolve("feature"))
        self.assertIn("feature", w.inbox.lines[0])

    def test_a_detached_head_is_not_main_either(self):
        w = self.w
        w.repo.detach(w.a)
        w.runs = [run(w.b)]
        self.assertEqual([], w.tick())
        self.assertEqual(1, len(w.inbox.lines))

    def test_it_fetches_only_when_the_green_commit_is_not_held_yet(self):
        w = self.w
        w.runs = [run(w.b)]
        w.tick()
        self.assertEqual(1, w.repo.fetches)
        w.now += 120
        w.runs = [run(w.a)]
        w.tick()
        self.assertEqual(1, w.repo.fetches, "a green commit already held asks no fetch")

    def test_a_green_run_of_a_commit_origin_main_does_not_hold_moves_nothing(self):
        w = self.w
        w.runs = [run("f" * 40)]
        self.assertEqual([], w.tick())
        self.assertEqual(w.a, w.repo.resolve("main"))

    def test_it_reads_the_runs_at_most_once_a_minute(self):
        w = self.w
        w.runs = [run(w.a)]
        w.tick()
        w.now += 30
        w.tick()
        self.assertEqual(1, len(w.reads))
        w.now += 31
        w.tick()
        self.assertEqual(2, len(w.reads))

    def test_runs_that_cannot_be_read_move_nothing(self):
        w = self.w

        def failing():
            raise RuntimeError("gh: no network")
        self.assertEqual([], binfollow.follow_step(w.repo, failing, w.store, w.now, w.ran_at, inbox=w.inbox))
        self.assertEqual(w.a, w.repo.resolve("main"))


class FollowCommitTest(unittest.TestCase):
    def test_a_commit_the_pushers_suite_proved_green_is_followed_at_once(self):
        """selfpush's trigger: its pre-push hook ran the whole suite on exactly the pushed tree."""
        w = World()
        w.repo.fetch()
        outcome = binfollow.follow_commit(w.repo, w.c)
        self.assertEqual(binfollow.Advance(w.a, w.c), outcome)
        self.assertEqual(w.c, w.repo.resolve("main"))

    def test_the_same_rules_hold_for_it(self):
        w = World()
        w.repo.fetch()
        w.repo.edit()
        outcome = binfollow.follow_commit(w.repo, w.c)
        self.assertIsInstance(outcome, binfollow.Hold)
        self.assertEqual(w.a, w.repo.resolve("main"))


class WordsTest(unittest.TestCase):
    def test_selfpush_says_what_the_follow_did(self):
        self.assertIn("advanced ~/bin", binfollow.follow_words(binfollow.Advance("a" * 40, "b" * 40)))
        self.assertIn("NOT advanced", binfollow.follow_words(binfollow.Hold("dirty", "a" * 40, "tracked changes")))
        self.assertIn("already contains", binfollow.follow_words(None))


class WiringTest(unittest.TestCase):
    def test_a_host_with_no_checkout_follows_nothing_and_reads_no_runs(self):
        from agentctl.binfollowstep import bin_follow
        reads = []

        class Runs:
            def main_runs(self, *a, **kw):
                reads.append(a)
                return []
        self.assertEqual([], bin_follow(None, Runs(), Store(), 1000.0, {}, inbox=Inbox()))
        self.assertEqual([], reads)

    def test_the_step_reads_agentctls_tests_yml_on_main_for_the_live_checkout(self):
        from agentctl.binfollowstep import bin_follow
        w = World()

        class Runs:
            def main_runs(self, o_r, wfile, *a, **kw):
                self.asked = (o_r, wfile)
                return [run(w.b)]
        runs = Runs()
        lines = bin_follow(w.repo, runs, w.store, 1000.0, {}, inbox=w.inbox)
        self.assertEqual(("pawelkrupinski/agentctl", "tests.yml"), runs.asked)
        self.assertEqual(w.b, w.repo.resolve("main"))
        self.assertEqual(1, len(lines))

    def test_the_sync_loop_runs_the_follow_among_its_maintenance_steps(self):
        from agentctl import syncmaintenance
        steps = syncmaintenance.maintenance_steps("", None, None, lambda: 0.0, None, runs=None, live=None, ran_at={}, threads={}, route_seen={},
                                                  snapshot=lambda: None, inbox=Inbox())
        self.assertIn("bin follow", [name for name, _ in steps])


if __name__ == "__main__":
    unittest.main()
