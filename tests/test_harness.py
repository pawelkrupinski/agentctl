"""The shared harness (tests/harness.py): the environment is the harness's, a hang fails within the per-test timeout,
and a test that fakes the stdlib's clock fails."""
import contextlib, io, json, os, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from fake_runner import FakeRunner  # noqa: E402
import harness  # noqa: E402


class HermeticEnvironmentTest(unittest.TestCase):
    def test_home_path_and_git_config_are_the_harnesss(self):
        self.assertNotEqual(os.environ["HOME"], harness.REAL_HOME)
        self.assertEqual(A.HOME, os.environ["HOME"])
        self.assertTrue(os.environ["PATH"].endswith(":" + harness.SYSTEM_PATH))
        self.assertEqual(os.listdir(os.environ["PATH"].split(":")[0]) and
                         set(os.listdir(os.environ["PATH"].split(":")[0])) - {"python3", "git", "node"}, set())
        self.assertFalse([k for k in os.environ if k.startswith("SDKMAN_")] + [k for k in ("JAVA_HOME", "GH_TOKEN")
                                                                              if k in os.environ])
        name = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(name, "t")
        self.assertEqual(os.environ["GIT_CONFIG_NOSYSTEM"], "1")

    def fresh_process(self, **outer):
        """What a test process the harness sets up sees when the shell running the suite holds `outer`: its environment's
        PREPUSH_* names, the epoch of a local wall time (test_maintain_passes' clock) and a local-time line (a golden's)."""
        code = "import datetime, json, os, sys, time; sys.path.insert(0, sys.argv[1]); import harness; " \
               "print(json.dumps({'prepush': sorted(k for k in os.environ if k.startswith('PREPUSH_')), " \
               "'wall': datetime.datetime(2026, 11, 25, 10).timestamp(), 'line': time.strftime('%H:%M', time.localtime(86400 * 3))}))"
        with tempfile.TemporaryDirectory() as tmp:  # the child's harness makes its home under TMPDIR
            env = {k: v for k, v in os.environ.items() if k != "AGENTCTL_TEST_HOME"}  # a process not set up yet
            env.update(outer, TMPDIR=tmp)
            out = subprocess.run([sys.executable, "-c", code, HERE], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_a_lands_hook_knobs_never_reach_a_test(self):
        """ISSUE 20261201T050646-c4469d (red 411's land): `agentctl land` pushes with tool_env's PREPUSH_BASELINE_DIR, the
        movies hook's known-red baseline, and agentctl's pre-push suite inherited it: test_land's known-red baseline test
        read the lander's directory, and every land of an agentctl change failed it. The movies hook's knobs a land or a
        batch push exports (PREPUSH_BASELINE_DIR, _REMOTE_RUN, _REUSE_FAST, _SKIP) never reach a test."""
        self.assertEqual(self.fresh_process(PREPUSH_BASELINE_DIR="/lander/reds/baseline-out", PREPUSH_REUSE_FAST="1",
                                            PREPUSH_REMOTE_RUN="7", PREPUSH_SKIP="sbt")["prepush"], [])

    def test_one_zone_whatever_the_machines(self):
        """RED 411 (RED 282 before it): the expectations are recorded on the CET laptop and checked on UTC runners, and a
        local wall time's epoch (test_maintain_passes' orphan_duty time) or a local-time line (red_claim's golden digest)
        read an hour later there. Every test runs in the harness's one fixed zone, whatever the machine's."""
        seen = {zone: self.fresh_process(TZ=zone) for zone in ("UTC", "America/New_York", "Asia/Tokyo", "Europe/Warsaw")}
        self.assertEqual({zone: (got["wall"], got["line"]) for zone, got in seen.items()},
                         dict.fromkeys(seen, (1795597200.0, "01:00")))

    def test_a_zone_a_test_sets_ends_with_it(self):
        """A test may set its own zone (TZ, then time.tzset()); the harness put os.environ back after it but not the C
        library's zone, so the tests after it in the worker read that zone (test_redclaim_paths' UTC). Both end with it."""
        class Tokyo(unittest.TestCase):
            def runTest(self):
                os.environ["TZ"] = "Asia/Tokyo"
                time.tzset()
        Tokyo().run(unittest.TestResult())
        self.assertEqual((os.environ.get("TZ"), time.strftime("%H:%M", time.localtime(86400 * 3))),
                         (harness.HARNESS_ZONE, "01:00"))


class NoDetachedMaintenanceTest(unittest.TestCase):
    def test_a_commit_leaves_no_maintenance_lock_behind(self):
        """git's detached auto-maintenance held objects/maintenance.lock past the commit that started it, and a repo
        copied right after (the template's copytree) failed on the vanishing lock: the harness turns it off."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            seen = 0
            for i in range(30):
                with open(os.path.join(d, "f"), "w") as f:
                    f.write(f"{i}\n")
                subprocess.run(["git", "-C", d, "add", "f"], check=True)
                subprocess.run(["git", "-C", d, "commit", "-qm", f"c{i}"], check=True)
                seen += os.path.exists(os.path.join(d, ".git", "objects", "maintenance.lock"))
            self.assertEqual(seen, 0, "a detached `git maintenance run --auto` after a commit")


class TimeoutAndClockTest(unittest.TestCase):
    def outcome(self, body, timeout=None):
        saved = harness.TIMEOUT
        if timeout:
            harness.TIMEOUT = timeout
        case = type("Inner", (unittest.TestCase,), {"runTest": body})()
        res = unittest.TestResult()
        try:
            case.run(res)
        finally:
            harness.TIMEOUT = saved
        return res

    def test_a_hang_fails_within_the_per_test_timeout(self):
        """The hang is CUT, not waited out: the body never reaches its end. No wall-clock bound on the run (one failed
        once under a laptop load of 70: the alarm's handler waits for the CPU like everything else)."""
        done = []
        res = self.outcome(lambda self: (time.sleep(30), done.append(True)), timeout=1)
        self.assertEqual(done, [], "the sleep ran to its end: the per-test timeout never cut it")
        self.assertEqual(len(res.errors), 1)
        self.assertIn("TestTimeout", res.errors[0][1])

    def test_a_busy_spin_fails_within_the_per_test_timeout(self):
        def spin(self):
            while True:
                pass
        res = self.outcome(spin, timeout=1)
        self.assertIn("per-test timeout", res.errors[0][1])

    def test_faking_the_stdlib_clock_fails_the_test_and_is_undone(self):
        real = time.sleep
        res = self.outcome(lambda self: setattr(time, "sleep", lambda s: None))
        self.assertIs(time.sleep, real)
        self.assertEqual(len(res.failures), 1)
        self.assertIn("time.sleep", res.failures[0][1])

    def test_a_fake_runner_never_reaches_the_stdlibs_and_ends_with_the_test(self):
        def body(self):
            A.wire_runner(FakeRunner(run=lambda argv, **kw: A.subprocess.CompletedProcess(argv, 0, "faked", "")))
            self.assertEqual(A.run_cmd(["false"]).stdout, "faked")  # agentctl's runs go through it
            subprocess.run(["true"], timeout=40)  # the stdlib's own run is untouched (its timeout bounds a broken run)
        res = self.outcome(body)
        self.assertEqual((res.failures, res.errors), ([], []))
        self.assertIs(type(A.process_runner()), A.ProcessRunner)  # a forgotten restore never reaches the next test

    def test_agentctls_sleep_is_the_stdlibs_and_its_clock_reads_are_the_test_clocks(self):
        """THE CLOCK IS PASSED IN: a test cannot fake agentctl's time behind its back (the sleep is the stdlib's, never
        patched); what agentctl reads from the module's `time` is the default test clock (DefaultClockTest)."""
        self.assertIs(A.time.sleep, time.sleep)

    def test_a_clock_main_wired_ends_with_the_test(self):
        """agentctl CI red since e4d02a4 (2026-11-25): main(clock=FakeClock) wires the inbox's clock (cli's
        wire_collaborators) process-wide, and it stayed wired after the test. The next test in that worker stamped its
        inbox entries with the previous test's standing clock, behind the wall; test_orphans' infra-retry test read its
        `crashed: StoreUnavailable` verdict as older than its submit and escalated an UNLANDED ORPHAN -- on CI's
        4-worker order, never in the laptop's. Every test starts from the import-time wiring: the wall's clock."""
        from fake_clock import FakeClock

        def body(self):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                A.main(["ci-why", "--help"], clock=FakeClock(harness._REAL_TIME["time"]() - 1000))  # wires, then argparse exits
        res = self.outcome(body)
        self.assertEqual((res.failures, res.errors), ([], []))
        stamped = A.epoch_now()  # what the process's clock readers (and, then, its inbox entries) were stamped with
        self.assertLess(abs(stamped - harness.default_clock().time()), 60, "the process still reads the finished test's clock")

    def test_a_thread_left_running_fails_the_test_that_started_it(self):
        """2026-11-26 (tests #289 / #285): test_real_elapsed's status reads slept on after it ended and called
        epoch_now() inside the next test in the worker -- a golden faking it, whose digest moved. A thread a test leaves
        running past the grace fails that test; one its cleanup ends passes."""
        import threading
        gone = threading.Event()

        class Leaky(unittest.TestCase):
            def runTest(self):
                threading.Thread(target=gone.wait, args=(harness.THREAD_GRACE + 3,), daemon=True, name="stray").start()

        class Tidy(unittest.TestCase):
            def runTest(self):
                done = threading.Event()
                threading.Thread(target=done.wait, args=(30,), daemon=True, name="tidy").start()
                self.addCleanup(done.set)
        self.addCleanup(gone.set)
        res = unittest.TestResult()
        Leaky().run(res)
        self.assertEqual(len(res.failures), 1)
        self.assertIn("stray", res.failures[0][1])
        res = unittest.TestResult()
        Tidy().run(res)
        self.assertEqual(res.failures, [])

    def test_an_agentctl_function_left_faked_fails_the_test_and_is_undone(self):
        """2026-11-18: RecoveryTest (test_red_crash_loop) faked ci_state_load twice in one test and its tearDown put
        the first fake back; the next test in that worker, test_cistate's snapshot test, read a snapshot without a
        gate: KeyError 'gate', once in a suite run. A replaced agentctl function now fails the test that left it, and
        is restored before the next one."""
        real = A.ci_state_load

        class Leaky(unittest.TestCase):
            def fake(self):
                self.saved = A.ci_state_load
                A.ci_state_load = lambda o_r, now: {"latest": {}}

            def runTest(self):
                self.fake()
                self.fake()  # the second fake saves the first as "real"

            def tearDown(self):
                A.ci_state_load = self.saved
        res = unittest.TestResult()
        Leaky().run(res)
        self.assertIs(A.ci_state_load, real, "restored before the next test")
        self.assertEqual(len(res.failures), 1)
        self.assertIn("ci_state_load", res.failures[0][1])


if __name__ == "__main__":
    unittest.main()


class DefaultClockTest(unittest.TestCase):
    """A code path falling back to the default clock reads the TEST's clock, never the wall (the flake family of 81d50c0,
    3fdf8a8 and 5490672: a test stamped on a frozen FakeClock while the code read the wall, failing only in a slow run)."""

    def wall(self):
        return harness._REAL_TIME["time"]()

    def test_a_default_clock_reads_the_lagging_test_clock(self):
        lag = self.wall() - A.Clock().time()
        self.assertAlmostEqual(lag, harness.TEST_CLOCK_LAG, delta=5)
        self.assertAlmostEqual(self.wall() - A.Clock().monotonic(), harness.TEST_CLOCK_LAG, delta=5)

    def test_an_agentctl_modules_time_is_the_test_clock_and_the_wall_read_is_counted(self):
        """The guard: an agentctl module's `time.time()` (tests/test_wall_reads.py keeps production from one) reads the
        test clock; `clock.wall_epoch()` (a file's mtime lives on the wall) is the wall and is counted in
        harness.WALL_READS, so the family's remaining readers stay visible."""
        import agentctl.livestream as core  # any module that reads the clock through `time`
        before = len(harness.WALL_READS)
        self.assertAlmostEqual(self.wall() - core.time.time(), harness.TEST_CLOCK_LAG, delta=5)
        self.assertEqual(len(harness.WALL_READS), before)
        self.assertAlmostEqual(A.wall_epoch(), self.wall(), delta=5)
        self.assertEqual(len(harness.WALL_READS), before + 1)

    def test_the_default_clock_moves_only_when_slept_on(self):
        before = A.Clock().time()
        A.Clock().sleep(30)
        self.assertEqual(A.Clock().time(), before + 30)

    def test_each_test_starts_on_a_fresh_default_clock(self):
        A.Clock().sleep(1000)
        harness._reset_process_state()
        self.assertAlmostEqual(self.wall() - A.Clock().time(), harness.TEST_CLOCK_LAG, delta=5)
