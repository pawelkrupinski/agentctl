"""Ending an orphan (TERM, then KILL after the grace), the ps time layouts, and `maintain`'s once-a-day sweep. The stale-JVM
rules (orphan test JVMs, hogs, duplicates) and the idle-server rule moved to pruner's process rules (2026-12-30)."""
import argparse, contextlib, io, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402


class EndingTest(unittest.TestCase):
    def test_times_parse_both_ps_layouts(self):
        self.assertEqual(A.tosec("69-23:47:44"), 69 * 86400 + 23 * 3600 + 47 * 60 + 44)
        self.assertEqual(A.tosec("17537:13.68"), 17537 * 60 + 13.68)

    def test_an_orphan_ignoring_sigterm_is_killed_and_the_log_says_how(self):
        """Review 2026-11-26 (C 8.4): maint's kill sent SIGTERM only and logged "killed" though a TERM-ignoring JVM
        lived on (found again 15 min later); the JVM scan escalated. One ending now: TERM, then KILL after the grace."""
        p = subprocess.Popen([sys.executable, "-c", "import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                              "print('ready', flush=True)\ntime.sleep(60)"], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        logged, saved = [], (A.reap_log, os.environ.get("TERM_GRACE_SECONDS"))
        A.reap_log = lambda line, now: logged.append(line)
        os.environ["TERM_GRACE_SECONDS"] = "1"
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                A.kill_orphan("fixture", p.pid, [("fixture", p.pid, "1:00", "stale", "x")], [], {}, 1_000_000.0)
            p.wait(timeout=10)
        finally:
            A.reap_log = saved[0]
            os.environ.pop("TERM_GRACE_SECONDS") if saved[1] is None else os.environ.__setitem__("TERM_GRACE_SECONDS", saved[1])
            if p.poll() is None:
                p.kill()
        self.assertEqual(p.returncode, -9)
        self.assertRegex(logged[0], rf"^killed fixture pid {p.pid} \(SIGKILL after 1s\): stale")


class MaintainTest(unittest.TestCase):
    def test_the_sweep_runs_once_a_day_from_its_hour(self):
        runs, saved = [], (A.cmd_orphans, A.cmd_sweep, A.HOME)
        with contextlib.suppress(FileNotFoundError):  # a repeat in the same worker finds today's sweep stamped already
            os.remove(A.state_root("maintain.json"))
        tmp = tempfile.mkdtemp()
        A.cmd_orphans = lambda a, machine, now: runs.append(("reap", a.kill, a.safe)) or 0
        A.cmd_sweep = lambda a, st, machine, **_ports: runs.append(("sweep", a.dry_run)) or 0
        A.HOME = tmp
        os.environ["AGENTCTL_SWEEP_HOUR"] = "0"
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                for _ in range(3):
                    A.cmd_maintain(argparse.Namespace(dry_run=False, sweep=False), A.CurrentStore(A.process_store, A.epoch_now), A.FixedMachine(), inbox=case_context().inbox, looks=case_context().caches.main_looks, runs=case_context().runs)
        finally:
            A.cmd_orphans, A.cmd_sweep, A.HOME = saved
            os.environ.pop("AGENTCTL_SWEEP_HOUR")
        self.assertEqual(runs.count(("reap", True, True)), 3)
        self.assertEqual(runs.count(("sweep", False)), 1)


if __name__ == "__main__":
    unittest.main()
