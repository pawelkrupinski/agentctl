"""The tick's upkeep (2026-10-29: a full disk -- 109 proven-merged idle worktrees and 3,009 leaked test dirs): the
standing-OK cleanup, ended fixers' trees of closed reds, the test suite's old temp dirs."""
from functools import partial
import json, os, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context, fixed_machine  # noqa: E402
from fake_probes import registry  # noqa: E402
from fake_clock import on_clock  # noqa: E402
from fake_runner import FakeRunner  # noqa: E402
from agentctl.dockerprune import DockerReply, FakeDockerRunner  # noqa: E402


class UpkeepTest(unittest.TestCase):
    def setUp(self):
        self.saved = (A.fixer_records, A.close_worktree, A.red_active, A.user_temp_dir)
        self.tmp = tempfile.mkdtemp()
        self.calls, self.closed = [], []

    def tearDown(self):
        A.fixer_records, A.close_worktree, A.red_active, A.user_temp_dir = self.saved

    def test_an_upkeep_runs_the_standing_ok_cleanup_closes_closed_reds_fixer_trees_and_old_test_dirs(self):
        real_run = A.ProcessRunner().run

        def run(argv, **k):
            if "cleanup" in argv:
                self.calls.append(argv[2:])
                return A.subprocess.CompletedProcess(argv, 0, "== movies\n  delete worktree /x/movies-wt-old [old] abc: merged\n"
                                                              "cleanup: 12 s (movies 12 s)\n", "")
            return real_run(argv, **k)
        A.wire_runner(FakeRunner(run=run))
        live, done, open_, other = (os.path.join(self.tmp, n) for n in ("wt-live", "wt-done", "wt-open", "wt-other"))
        for p in (live, done, open_):
            os.makedirs(p)
        A.fixer_records = lambda: [{"worktree": live, "alive": True, "key": "k1"},
                                   {"worktree": done, "alive": False, "ended": "t", "key": "k2"},
                                   {"worktree": open_, "alive": False, "ended": "t", "key": "k3"},
                                   {"worktree": other, "alive": False, "ended": "t", "key": "k4"}]  # gone already
        A.red_active = lambda st: {"r3": {"data": {"key": "k3"}}}  # k3's red is still open
        A.close_worktree = lambda wt, now: self.closed.append(wt) or f"closed worktree {wt}"
        utmp = os.path.join(self.tmp, "T")
        os.makedirs(utmp)
        A.user_temp_dir = lambda: utmp
        old, new, foreign = (os.path.join(utmp, n) for n in ("agentctl-state-test-old", "agentctl-t-new", "tmpkeep"))
        for p in (old, new, foreign):
            os.makedirs(p)
        os.utime(old, (A.epoch_now() - 7200, A.epoch_now() - 7200))
        os.utime(foreign, (A.epoch_now() - 7200, A.epoch_now() - 7200))
        rotations, saved_rotate = [], A.rotate_logs
        A.rotate_logs = lambda: rotations.append(1) or []
        try:
            lines = A.run_upkeep(A.CurrentStore(A.process_store, A.epoch_now), docker=lambda runner: FakeDockerRunner(DockerReply(0, '', '')))
        finally:
            A.rotate_logs = saved_rotate
        self.assertEqual(rotations, [], "maintain rotates the logs (review 2026-11-26: both did)")
        self.assertEqual(self.calls, [["cleanup", "--execute", "--no-remote", "--deadline", "1200"]])  # its own stop first
        self.assertLess(A.UPKEEP_CLEANUP_DEADLINE + A.CLEANUP_REMOVE_RESERVE, A.UPKEEP_CLEANUP_BOUND)
        self.assertIn("cleanup: 12 s (movies 12 s)", lines)  # how long it took: in upkeep.log
        self.assertEqual(self.closed, [done])
        self.assertIn("delete worktree /x/movies-wt-old [old] abc: merged", lines)
        self.assertEqual((os.path.exists(old), os.path.exists(new), os.path.exists(foreign)), (False, True, True))
        self.assertIn("upkeep", [n for n, _ in A.sync_steps("/r", utmp, "o/r", *on_clock(A.Clock()), registry(A), governor=None, bounded=case_context().caches.bounded, detached=case_context().runner.detached,
                identity_known=case_context().caches.identity_known, landed_looked=case_context().caches.landed_looked,
                machine=case_context().machine, production=case_context().caches.production,
                ran_at=case_context().caches.ran_at, regen_answered=case_context().caches.regen_answered,
                route_seen=case_context().caches.route_seen, runs=case_context().runs,
                status=case_context().caches.status, tick_facts=case_context().caches.tick_facts,
                zombies_seen=case_context().caches.zombies_seen, inbox=case_context().inbox, leases=case_context().leases)])  # the laptop's, never ci-runner's
        self.assertNotIn("upkeep", [n for n, _ in A.server_steps("/r", utmp, lambda f: f, *on_clock(A.Clock()), registry(A), batch_said=case_context().caches.batch_said, behind_said=case_context().caches.behind_said,
                blocker=case_context().caches.status.blocker, bounded=case_context().caches.bounded,
                detached=case_context().runner.detached, flow_bounds=case_context().caches.flow_bounds,
                identity_known=case_context().caches.identity_known, inbox=case_context().inbox,
                kept_known=case_context().caches.kept_known, lander_landed_at=case_context().caches.lander_landed_at,
                landed_looked=case_context().caches.landed_looked, link_reads=case_context().caches.link_reads,
                machine=case_context().machine, main_fetched=case_context().caches.main_fetched,
                missing_row_said=case_context().caches.missing_row_said,
                never_green_at=case_context().caches.never_green_at, others_said=case_context().caches.others_said,
                overlap_known=case_context().caches.overlap_known, policy_said=case_context().caches.policy_said,
                production=case_context().caches.production, ran_at=case_context().caches.ran_at,
                retired=case_context().caches.retired, runs=case_context().runs,
                tick_facts=case_context().caches.tick_facts, trailer_fixes=case_context().caches.trailer_fixes,
                zombies_seen=case_context().caches.zombies_seen, sleeps=case_context().sleeps, looks=case_context().caches.main_looks, leases=case_context().leases)])

    def test_the_upkeep_runs_at_most_hourly_in_its_own_thread(self):
        runs = []
        saved = A.run_upkeep
        A.run_upkeep = lambda store: runs.append(1) or []
        ran: dict[str, float] = {}
        threads: dict = {}  # the process's Caches.bounded
        try:
            self.assertTrue(A.maybe_upkeep(A.CurrentStore(A.process_store, A.epoch_now), now_=10_000.0, machine=fixed_machine(), ran_at=ran, threads=threads, inbox=case_context().inbox))
            threads["upkeep"].join(5)
            self.assertEqual(A.maybe_upkeep(A.CurrentStore(A.process_store, A.epoch_now), now_=10_000.0 + 60, machine=fixed_machine(), ran_at=ran, threads=threads, inbox=case_context().inbox), [])
            self.assertEqual(runs, [1])
        finally:
            A.run_upkeep = saved


class DiskTest(unittest.TestCase):
    def test_a_low_disk_runs_the_upkeep_first_and_opens_wd_only_if_it_stays_low(self):
        runs, saved = [], A.run_upkeep
        A.run_upkeep = lambda store: runs.append(1) or []
        os.environ["AGENTCTL_DISK_MIN_GB"] = "1e12"  # far more than any disk: low
        ran, threads = {"upkeep": 10_000.0}, {}  # an upkeep ran a minute ago: not hourly yet
        try:
            # low, an upkeep just ran (the 10-min floor) and it is done: WD opens
            self.assertTrue(A.maybe_upkeep(A.CurrentStore(A.process_store, A.epoch_now), now_=10_060.0, machine=fixed_machine(), ran_at=ran, threads=threads, inbox=case_context().inbox)[0].startswith("WD: "))
            self.assertEqual([c for c in A.open_conditions(A.CurrentStore(A.process_store, A.epoch_now)) if c["key"] == "disk-free"][0]["kind"], "INVARIANT")
            ran["upkeep"] = 0.0
            out = A.maybe_upkeep(A.CurrentStore(A.process_store, A.epoch_now), now_=20_000.0, machine=fixed_machine(), ran_at=ran, threads=threads, inbox=case_context().inbox)  # low: the upkeep runs at once
            threads["upkeep"].join(5)
            self.assertIn("the disk is low", out[0])
            self.assertEqual(runs, [1])
            [c] = [c for c in A.open_conditions(A.CurrentStore(A.process_store, A.epoch_now)) if c["key"] == "disk-free"]
            self.assertEqual(c["probe"]["kind"], "disk_free")
            os.environ["AGENTCTL_DISK_MIN_GB"] = "0"
            self.assertIs(A.run_probe(partial(A.probe_disk_free, machine=fixed_machine()), {"min_gb": 0}).ok, A.Answer.YES)  # the same check passes: the condition closes
        finally:
            A.run_upkeep = saved
            os.environ.pop("AGENTCTL_DISK_MIN_GB", None)


class RunQueueTest(unittest.TestCase):
    """2026-11-27: a run queue of 91/118/120 on 18 cores went unnoticed for hours: over 3x the cores for 10 min is the WL
    invariant, an owner-visible INVARIANT condition that closes by itself."""

    def setUp(self):
        self.m = fixed_machine(cores=18, load1=100.0, load5=118.0)

    @property
    def probe(self):
        return partial(A.probe_run_queue, machine=self.m)

    def test_the_probe_fails_only_over_three_times_the_cores(self):
        self.assertIs(A.run_probe(self.probe, {"factor": 3.0}).ok, A.Answer.NO)
        self.m.update(load5=50.0)
        self.assertIs(A.run_probe(self.probe, {"factor": 3.0}).ok, A.Answer.YES)

    def test_wl_opens_only_after_ten_minutes_and_is_an_invariant(self):
        store = A.CurrentStore(A.process_store, A.epoch_now)
        self.assertEqual(A.RUN_QUEUE_ESCALATE_AFTER, 600)
        self.assertEqual(A.run_queue_invariant(store, self.m, inbox=case_context().inbox), [], "the first sighting: pending, a burst opens nothing")
        saved, A.RUN_QUEUE_ESCALATE_AFTER = A.RUN_QUEUE_ESCALATE_AFTER, 0
        try:
            self.assertTrue(A.run_queue_invariant(store, self.m, inbox=case_context().inbox)[0].startswith("WL: "))
        finally:
            A.RUN_QUEUE_ESCALATE_AFTER = saved
        [c] = [c for c in A.open_conditions(store) if c["key"] == "run-queue"]
        self.addCleanup(A.close_condition, c, "closed by hand: the test's own WL leaves no open condition for a repeat", store, registry(A), case_context().inbox)
        self.assertEqual((c["kind"], c["probe"]["kind"]), ("INVARIANT", "run_queue"))


if __name__ == "__main__":
    unittest.main()
