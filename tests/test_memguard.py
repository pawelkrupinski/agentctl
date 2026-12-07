"""THE MEMORY GUARD (lib/agentctl/memguard.py its decision, memguardrun.py its pass, invariant WG): an agent-descended process
past its cap is stopped, by its pid alone; a user's app, a Claude session, a process outside every agent tree and a ticketed
process within its ticket never are; while swap is nearly full the machine's top consumer goes if it is the agent's.
2026-12-06: two `python3 jfr_collapse.py` an agent ran by hand grew to 199 and 175 GB and filled the swap."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import fixed_machine, recording_inbox  # noqa: E402

GB = 1024 * 1024
TREES = ("/work/wt/",)
CLAUDE = "/usr/local/bin/claude --resume"
PY = "python3 jfr_collapse.py jfr/base-boot.jfr"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def proc(pid, ppid, command, gb, cwd=None):
    return A.GuardProcess(pid, ppid, command, int(gb * GB), cwd)


def judge(procs, swap=(0, 0), tickets=(), cap=24.0, swap_pct=85.0, floor=8.0):
    return {j.pid: j for j in A.guard_decide(procs, swap[0], swap[1], tickets, TREES, cap, swap_pct, floor)}


class DecisionTest(unittest.TestCase):
    TREE = [proc(1, 0, "/sbin/launchd", 0.1), proc(10, 1, CLAUDE, 1.0), proc(11, 10, "-zsh", 0.01)]

    def test_an_agent_descended_process_over_the_cap_is_stopped(self):
        got = judge(self.TREE + [proc(75466, 11, PY, 199)])
        self.assertEqual({p: j.level for p, j in got.items()}, {75466: A.GuardLevel.STOP})
        self.assertIn("199.0 GB", got[75466].why)

    def test_under_the_cap_is_ok_and_near_it_a_warning(self):
        self.assertEqual(judge(self.TREE + [proc(20, 11, PY, 5)]), {})
        self.assertEqual(judge(self.TREE + [proc(20, 11, PY, 20)])[20].level, A.GuardLevel.WARN)

    def test_a_process_of_no_agent_is_never_judged(self):
        outside = [proc(1, 0, "/sbin/launchd", 0.1), proc(30, 1, "-zsh", 0.01), proc(31, 30, PY, 199, cwd="/Users/owner/Downloads")]
        self.assertEqual(judge(outside), {})

    def test_a_process_working_in_an_agent_tree_is_the_agents(self):
        self.assertEqual(judge([proc(31, 1, PY, 30, cwd="/work/wt/movies-x/jfr")])[31].level, A.GuardLevel.STOP)

    def test_a_users_app_a_session_and_a_service_are_never_stopped(self):
        procs = self.TREE + [proc(40, 11, CHROME, 90), proc(41, 11, "/usr/local/bin/mongod --config x", 90),
                             proc(42, 11, "com.apple.Virtualization.VirtualMachine", 90), proc(10, 1, CLAUDE, 90)]
        procs = [p for p in procs if not (p.pid == 10 and p.footprint_kb < 90 * GB)]
        self.assertEqual(judge(procs, swap=(80_000, 80_000)), {})

    def test_a_ticketed_process_may_hold_its_tickets_memory_and_no_more(self):
        ticket = [{"pid": 11, "mem": 40.0}]
        self.assertEqual(judge(self.TREE + [proc(50, 11, "java -Xmx40g", 28)], tickets=ticket), {})
        self.assertEqual(judge(self.TREE + [proc(50, 11, "java -Xmx40g", 41)], tickets=ticket)[50].level, A.GuardLevel.STOP)
        self.assertEqual(judge(self.TREE + [proc(50, 11, "java", 30)], tickets=[{"pid": 11, "mem": 2.0}])[50].level, A.GuardLevel.STOP)

    def test_swap_nearly_full_stops_the_top_consumer_when_it_is_the_agents(self):
        procs = self.TREE + [proc(60, 11, PY, 10), proc(61, 11, PY, 4)]
        self.assertEqual(set(judge(procs, swap=(70_000, 80_000))), {60})
        self.assertEqual(judge(procs, swap=(40_000, 80_000)), {}, "swap half full: nothing stops under the cap")

    def test_swap_pressure_spares_a_top_consumer_that_is_not_the_agents_or_is_small_or_ticketed(self):
        swap = (79_000, 80_000)
        self.assertEqual(judge(self.TREE + [proc(62, 1, CHROME, 30), proc(63, 11, PY, 10)], swap=swap), {})
        self.assertEqual(judge(self.TREE + [proc(64, 11, PY, 3)], swap=swap), {}, "under the floor")
        self.assertEqual(judge(self.TREE + [proc(65, 11, PY, 10)], swap=swap, tickets=[{"pid": 11, "mem": 12.0}]), {})

    def test_every_judgement_is_in_the_worst_first_order(self):
        got = A.guard_decide(self.TREE + [proc(70, 11, PY, 30), proc(71, 11, PY, 20), proc(72, 11, PY, 90)], 0, 0, (), TREES, 24.0, 85.0, 8.0)
        self.assertEqual([j.pid for j in got], [72, 70, 71])


class Recorder:
    def __init__(self):
        self.pids = []

    def __call__(self, pid, grace):
        self.pids.append(pid)
        return "SIGTERM, 0s"


def ps_text(*rows):
    return "\n".join(f"{pid} {ppid} {cmd}" for pid, ppid, cmd, _gb in rows)


class PassTest(unittest.TestCase):
    ROWS = [(1, 0, "/sbin/launchd", 0.1), (10, 1, CLAUDE, 1), (11, 10, "-zsh", 0.01), (75466, 11, PY, 199),
            (75467, 11, PY, 175), (80, 1, CHROME, 60), (81, 11, "python3 ok.py", 2)]

    def machine(self, rows=None, **fields):
        rows = rows or self.ROWS
        return fixed_machine(ps=ps_text(*rows), ps_cols=["pid", "ppid", "command"],
                             footprints={str(p): int(gb * GB) for p, _pp, _c, gb in rows}, cwds={"75466": "/work/wt/lane"}, **fields)

    def run_pass(self, machine, end=None, inbox=None, tickets=()):
        end, inbox = end or Recorder(), inbox or recording_inbox()
        got = A.guard_pass(machine, tickets, end, inbox, TREES, 24.0, 85.0, 8.0, 1.0)
        return got, end, inbox

    def test_each_process_past_the_cap_is_ended_by_its_pid_and_nothing_else(self):
        (ok, detail), end, _inbox = self.run_pass(self.machine())
        self.assertTrue(ok)
        self.assertEqual(sorted(end.pids), [75466, 75467])
        self.assertIn("pid 75466", detail)

    def test_the_owner_is_told_and_the_session_of_the_worktree_too(self):
        _got, _end, inbox = self.run_pass(self.machine())
        said = inbox.verdicts()
        self.assertTrue(any(v.startswith("MEMORY GUARD: stopped pid 75466") and "199.0 GB" in v and "jfr_collapse.py" in v for v in said), said)
        self.assertTrue(any(v.startswith("ended by signal: the memory guard stopped your pid 75466") for v in said), said)
        self.assertEqual(sum(v.startswith("MEMORY GUARD") for v in said), 2, "the second one has no worktree: only the owner's entry")
        self.assertEqual({e["kind"] for e in inbox.entries}, {"MEMORY_GUARD", "ENDED"})

    def test_a_pid_reused_since_it_was_read_is_never_ended(self):
        machine = self.machine()
        stale = A.GuardJudgement(75466, "python3 something_else.py", A.GuardLevel.STOP, 199 * GB, "x")
        self.assertFalse(A._guard_pid_unchanged(machine, stale))
        self.assertTrue(A._guard_pid_unchanged(machine, A.GuardJudgement(75466, PY, A.GuardLevel.STOP, 199 * GB, "x")))

    def test_nothing_past_the_cap_ends_nothing(self):
        (ok, detail), end, inbox = self.run_pass(self.machine([r for r in self.ROWS if r[0] in (1, 10, 11, 80, 81)]))
        self.assertEqual((ok, end.pids, inbox.entries), (True, [], []))
        self.assertIn("no agent process past 24 GB", detail)

    def test_a_governor_ticket_raises_the_cap_of_the_work_under_it(self):
        _got, end, _inbox = self.run_pass(self.machine(), tickets=[{"pid": 11, "mem": 190.0}])
        self.assertEqual(end.pids, [75467 - 1 + 0] if False else [75466])

    def test_a_cap_of_zero_or_less_is_the_default_never_a_stop_of_everything(self):
        for bad in ("0", "-5", "nan"):
            os.environ["AGENTCTL_MEM_GUARD_CAP_GB"] = bad
            try:
                self.assertEqual(A.knob_mem_guard_cap_gb(), A.MEM_GUARD_CAP_GB, bad)
            finally:
                del os.environ["AGENTCTL_MEM_GUARD_CAP_GB"]

    def test_the_guard_is_off_with_its_switch(self):
        os.environ["AGENTCTL_MEM_GUARD"] = "0"
        try:
            ok, detail = A.inv_wg(self.machine(), [], recording_inbox(), end=Recorder())
        finally:
            del os.environ["AGENTCTL_MEM_GUARD"]
        self.assertIn("off", detail)


class OnlyPids:
    """This host's machine seen through a few pids: a real child is judged, nothing else the laptop runs ever is."""

    def __new__(cls, only):
        host = A.HostMachine()
        host.process_rows = lambda cols, pids=(), wide=False: A.ps_rows(cols, tuple(set(pids or only) & only), wide) if (set(pids or only) & only) else []
        return host


class RealChildTest(unittest.TestCase):
    CODE = "import sys,time\nx = b'x' * (400 << 20)\nprint('ready', flush=True)\ntime.sleep(60)"

    @unittest.skipUnless(sys.platform in ("darwin", "linux"), "footprints are read through libproc or /proc")
    def test_a_real_child_allocating_past_a_tiny_cap_is_stopped(self):
        with tempfile.TemporaryDirectory() as d:
            tree, work = os.path.realpath(d) + "/", os.path.join(d, "lane")
            os.mkdir(work)
            child = subprocess.Popen([sys.executable, "-c", self.CODE], cwd=work, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(child.stdout.readline().strip(), "ready")
                inbox = recording_inbox()
                ok, detail = A.guard_pass(OnlyPids({child.pid}), [], A.end_process, inbox, (tree,), 0.1, 85.0, 8.0, 5.0)
                self.assertTrue(ok, detail)
                self.assertEqual(child.wait(timeout=15), -15, "ended by SIGTERM")
                self.assertTrue(any(v.startswith(f"MEMORY GUARD: stopped pid {child.pid}") for v in inbox.verdicts()), inbox.verdicts())
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                child.stdout.close()


if __name__ == "__main__":
    unittest.main()
