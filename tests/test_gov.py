"""THE GOVERNOR (the owner, 2026-10-27: "one governor for laptop memory and CPU"): work is admitted by its expected memory
against the budget, live free memory and pressure, in priority order (red > check > agent > measure); an idle kept sbt
server is evicted first when something needs room; a shell holds its ticket on an inherited descriptor."""
import contextlib, glob, io, json, os, subprocess, sys, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A, TOOL  # noqa: E402
from harness import MachineFile, case_context, fixed_machine  # noqa: E402

KEYS = ("AGENTCTL_GOV_CPU_FACTOR", "AGENTCTL_RUNNERS_PAGE_CACHE", "AGENTCTL_GOV_DIR",
        "AGENTCTL_GOV_POLL", "AGENTCTL_GOV_BUDGET_GB", "AGENTCTL_GOV_RESERVE_GB", "AGENTCTL_GOV_EVICT_SETTLE",
        "KINOWO_SBT_WARM_STATE", "AGENTCTL_CHECKS_DIR", "AGENTCTL_MAX_CHECKS", "AGENTCTL_MACHINE")


class GovernorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.saved = {k: os.environ.get(k) for k in KEYS}
        # the governor's machine: 30 GB free, pressure 20, load 1 on 12 cores; a file, so `gov admit` processes read it too
        self.machine_file = MachineFile(os.path.join(self.d, "machine.json"), free_gb=30, pressure=20, load1=1.0)
        self.m = self.machine_file.probe
        os.environ.update(AGENTCTL_GOV_DIR=os.path.join(self.d, "gov"), AGENTCTL_MACHINE=self.machine_file.env_value(),
                          AGENTCTL_GOV_POLL="0.1",
                          AGENTCTL_GOV_BUDGET_GB="20", AGENTCTL_GOV_RESERVE_GB="3", AGENTCTL_GOV_EVICT_SETTLE="0",
                          KINOWO_SBT_WARM_STATE=os.path.join(self.d, "sbt-warm"),
                          AGENTCTL_CHECKS_DIR=os.path.join(self.d, "checks"), AGENTCTL_MAX_CHECKS="2")
        self.procs, self.tickets = [], []

    def tearDown(self):
        for t in self.tickets:
            t.release()
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                p.wait()
        for k, v in self.saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.tmp.cleanup()

    def set_free(self, gb):
        self.machine_file.update(free_gb=gb)

    def set_load(self, load1):
        """The load, which is also the busy cores while none is set (FixedMachine)."""
        self.machine_file.update(load1=float(load1))

    def capacity(self):
        return A.gov_capacity(A.gov_tickets(), A.gov_machine(self.m, case_context().clock.time()))

    def admit(self, cls, mem=None, **kw):
        with contextlib.redirect_stderr(io.StringIO()):
            t = A.gov_admit(cls, mem, f"test {cls}", wait=kw.pop("wait", False), machine=self.m, leases=case_context().leases, clock=case_context().clock, **kw)
        if t:
            self.tickets.append(t)
        return t

    def aged(self, t, seconds):
        rec = A.read_record(t.path[:-5] + ".json")
        rec["at"] -= seconds
        A.write_json(t.path[:-5] + ".json", rec)

    def test_a_tickets_wait_admission_and_release_are_events_of_the_offline_log(self):
        """filelog.py: the governor's file-held state as transition events (opened waiting, admitted, released)."""
        t = self.admit("suite", 1, job="suite", cores=0)
        t.release()
        rows = [json.loads(x) for x in open(A.log_path())]
        mine = [(r["from_state"], r["to_state"], r["cause"]) for r in rows if r["item_id"] == os.path.basename(t.path)]
        self.assertEqual(mine, [(None, "waiting", "governor"), ("waiting", "admitted", "governor"),
                                ("admitted", "released", "work-ended")])

    def test_admitted_by_expected_memory_against_free_memory_less_the_reserve(self):
        self.set_free(5)
        self.assertIsNone(self.admit("agent", 5), "5 GB free less a 3 GB reserve is 2: no room for the 2.5 it needs now")
        self.set_free(6)
        self.assertIsNotNone(self.admit("agent", 5))

    def test_what_new_tickets_will_still_grow_into_is_counted(self):
        self.set_free(14)
        first = self.admit("agent", 5)
        self.assertIsNotNone(first)
        self.set_free(10)
        self.assertIsNone(self.admit("agent", 5), "10 free - 3 reserve - 5 still growing = 2: no room for 2.5")
        self.aged(first, A.GOV_RAMP + 1)
        self.assertIsNotNone(self.admit("agent", 5), "grown: its memory is in the free figure already")

    def test_the_budget_caps_what_is_admitted_whatever_is_free(self):
        for _ in range(3):
            t = self.admit("agent", 5)
            self.assertIsNotNone(t)
            self.aged(t, A.GOV_RAMP + 1)
        self.assertIsNone(self.admit("agent", 6), "15 + 6 GB over the 20 GB budget")
        self.assertIsNotNone(self.admit("agent", 5))

    def test_memory_pressure_stops_all_but_red_until_90(self):
        self.machine_file.update(pressure=80)
        self.assertIsNone(self.admit("agent"))
        self.assertIsNone(self.admit("check"))
        self.assertIsNotNone(self.admit("red"))

    def test_a_red_fix_is_admitted_whatever_the_memory_budget_or_pressure(self):
        """Nothing stops a gate fix, ever (the owner, 2026-10-31): no budget, free memory or pressure wait for red."""
        self.machine_file.update(pressure=99)
        os.environ.update(AGENTCTL_GOV_BUDGET_GB="1")
        self.set_free(0)
        self.assertIsNone(self.admit("check"))
        self.assertIsNotNone(self.admit("red", 5))

    def test_laptop_pressure_holds_other_work_with_its_reason(self):
        os.environ["AGENTCTL_LAPTOP_PRESSURE"] = "kernel memory pressure warn (level 2)"
        try:
            ok, why, _ = A.gov_fits("agent", 1, [], A.gov_machine(self.m, case_context().clock.time()))
            self.assertEqual((ok, why), (False, "laptop pressure: kernel memory pressure warn (level 2)"))
            self.assertTrue(A.gov_fits("red", 1, [], A.gov_machine(self.m, case_context().clock.time()))[0])
        finally:
            os.environ["AGENTCTL_LAPTOP_PRESSURE"] = "-"

    def set_busy(self, cores):
        self.machine_file.update(busy=float(cores))

    def m18(self):
        return {"cores": 18, "queues": self.m.load_averages(), "busy": A.gov_busy_cores(self.m)}

    def machine(self, load1, load5, cores=18):
        self.machine_file.update(load1=float(load1), load5=float(load5), cores=cores)

    def test_a_sustained_run_queue_starves_the_governor_however_few_cores_read_busy(self):
        """2026-11-27 10:30Z: uptime 91 / 118 / 120 on 18 cores (bursts of ~25 short `node` processes), yet gov status said
        load 13.6/18 and admitted 8 tickets: admission read only the busy cores. Busy 17 of 18, run queue 100, is starved;
        a burst (5-min low) is not; resumes only under LAPTOP_LOAD x the cores."""
        self.set_busy(13.6)
        self.machine(100, 100)
        cap = A.gov_capacity(tickets=[], m=self.m18())
        self.assertEqual(cap["state"], "starved")
        self.assertIsNone(self.admit("agent", 1), "paused on the run queue")
        self.assertIsNone(self.admit("check", 1))
        self.assertIsNotNone(self.admit("red", 1), "a red fix never waits")
        ok, why, _ = A.gov_fits("agent", 1, [], dict(A.gov_machine(self.m, case_context().clock.time()), cores=18))
        self.assertFalse(ok)
        self.assertIn("run queue 100", why)
        self.machine(100, 10)
        self.assertEqual(A.gov_capacity(tickets=[], m=self.m18())["state"], "starved", "kept: 1-min still over 2x")
        self.machine(30, 60)
        self.assertEqual(A.gov_capacity(tickets=[], m=self.m18())["state"], "ok", "under 2x: resumed")
        self.machine(100, 20)
        self.assertEqual(A.gov_capacity(tickets=[], m=self.m18())["state"], "ok", "a burst: the 5-min load is low")

    def test_red_fixes_are_admitted_under_starvation_but_only_two_at_once(self):
        """A fixer is small but unbounded in number: under a starved run queue (busy 13.6/18, queue 100) the first
        RED_STARVED_CAP red fixes go, a third waits for one to end; unstarved, red is never counted."""
        self.set_busy(13.6)
        self.machine(100, 100)
        self.assertIsNotNone(self.admit("red", 1))
        self.assertIsNotNone(self.admit("red", 1))
        self.assertIsNone(self.admit("red", 1), "a third red fix while starved waits")
        self.machine(10, 10)
        self.set_busy(2)
        self.assertIsNotNone(self.admit("red", 1), "not starved: red never waits")

    def test_pause_when_starved_resume_below_the_low_mark(self):
        """The owner, 2026-11-19: "if cpu is starved then pause until we have enough resources and resume when we have
        too much". Work waits once the cores busy pass 1.0x the machine's and goes again only under 0.8x (hysteresis:
        no thrashing at the line); red never waits."""
        n = self.m.cores()
        self.set_busy(n * 0.9)
        self.assertEqual(self.capacity()["state"], "ok")
        self.assertIsNotNone(self.admit("agent", 1))
        self.set_busy(n * 1.1)
        self.assertEqual(self.capacity()["state"], "starved")
        self.assertIsNone(self.admit("agent", 1), "starved: paused")
        self.assertIsNone(self.admit("check", 1), "a check pauses too")
        self.assertIsNotNone(self.admit("red", 1), "a red fix never waits")
        self.set_busy(n * 0.9)
        self.assertEqual(self.capacity()["state"], "starved", "between the marks: still paused")
        self.assertIsNone(self.admit("agent", 1))
        self.set_busy(n * 0.7)
        self.assertEqual(self.capacity()["state"], "ok")
        self.assertIsNotNone(self.admit("agent", 1), "under 0.8x: resumed")
        self.set_busy(n * 0.2)
        self.assertEqual(self.capacity()["state"], "spare")

    def test_busy_cores_are_measured_without_the_waiters_and_idle_claude_sessions(self):
        """2026-11-19 16:33: the load average read 46 on 18 cores while the processes used 5.2 cores -- the load counts
        threads waiting, not work. Busy is the CPU processes use, less the governor's own waiters and idle Claude
        sessions."""
        ps = os.path.join(self.d, "ps")
        with open(ps, "w") as f:
            f.write("250.0 /usr/bin/java -jar sbt-launch.jar\n"
                    " 50.0 /usr/bin/python3 /Users/x/bin/agentctl gov admit --fd 7 --ticket t\n"
                    "  3.0 /Users/x/.local/bin/claude --bg\n"
                    " 80.0 /Users/x/.local/bin/claude\n"
                    " 20.0 git status\n")
        with open(ps) as f:
            self.machine_file.update(busy=None, ps=f.read(), ps_cols=["pcpu", "args"])  # its own ticks unreadable
        self.assertAlmostEqual(A.gov_busy_cores(self.m), 3.5)

    def test_the_governor_runs_no_command_the_environment_names(self):
        """Review 2026-11-26 (D B1): the governor ran $AGENTCTL_GOV_*_PROBE (a shell string, later argv) for its free
        memory, load, busy cores and process table: any such variable was a command the governor ran. The machine is
        a MachineProbe now, picked once by cli: no reading runs a command an environment variable names."""
        marker = os.path.join(self.d, "ran")
        for k in ("AGENTCTL_GOV_FREE_PROBE", "AGENTCTL_GOV_LOAD_PROBE", "AGENTCTL_GOV_PRESSURE_PROBE",
                  "AGENTCTL_GOV_BUSY_PROBE", "AGENTCTL_GOV_PS_PROBE"):
            os.environ[k] = f"touch {marker}"
        try:
            m = A.gov_machine(self.m, case_context().clock.time())
            self.assertEqual((m["free"], m["pressure"], m["busy"]), (30.0, 20, 1.0), "the machine's own readings")
            out = subprocess.run([sys.executable, TOOL, "gov", "capacity"], capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertFalse(os.path.exists(marker), "a probe command ran")
        finally:
            for k in ("AGENTCTL_GOV_FREE_PROBE", "AGENTCTL_GOV_LOAD_PROBE", "AGENTCTL_GOV_PRESSURE_PROBE",
                      "AGENTCTL_GOV_BUSY_PROBE", "AGENTCTL_GOV_PS_PROBE"):
                os.environ.pop(k, None)

    def test_capacity_prints_one_line(self):
        self.set_busy(self.m.cores() * 0.2)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = A.cmd_gov(A.argparse.Namespace(gcmd="capacity"), self.m, leases=case_context().leases, clock=case_context().clock)
        self.assertEqual(rc, 0)
        line = out.getvalue().strip()
        self.assertRegex(line, r"^spare: [\d.]+ of \d+ cores busy")
        self.assertEqual(len(line.splitlines()), 1)

    def waiter(self, cls, at):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.procs.append(p)
        A.write_json(os.path.join(A.gov_dir(), f"w-{at:.6f}-{p.pid}.json"),
                     {"class": cls, "mem": 5, "label": f"queued {cls}", "pid": p.pid, "at": at})
        return p

    def test_priority_order_red_check_agent_measure_first_come_within_a_class(self):
        self.waiter("agent", time.time() - 10)
        self.assertIsNotNone(self.admit("red"), "red goes before a waiting agent")
        self.assertIsNotNone(self.admit("check"), "a check too")
        self.assertIsNone(self.admit("agent"), "an agent that came later waits behind the earlier one")
        self.assertIsNone(self.admit("measure"))

    def test_a_waiter_behind_the_head_blocks_cheaply_and_wakes_when_the_head_goes(self):
        """2026-11-19 15:35Z: ~13 sbt-warm waiters each re-read every waiter's liveness (two `ps` per waiter) every 2 s --
        ~170 short processes a second, a load of ~60 on 18 cores that held them all on the load factor. A waiter behind
        the head runs no process while it waits (a stat of the change mark, backing off), and goes as soon as the head
        leaves."""
        head = self.waiter("red", time.time() - 10)
        spawned = []
        saved = A.run_cmd

        def counting(args, *a, **kw):
            spawned.append(args)
            return saved(args, *a, **kw)
        A.run_cmd = counting
        got = []
        th = threading.Thread(target=lambda: got.append(self.admit("agent", 1, wait=True)))
        try:
            th.start()
            time.sleep(1.5)  # 15 polls at 0.1 s
            waiting = len(spawned)
            head.kill()
            head.wait()
            A.gov_bump()  # the head's own process removes its record and marks the change
            th.join(10)
        finally:
            A.run_cmd = saved
        self.assertLessEqual(waiting, 6, f"a waiter behind the head kept spawning: {spawned[:8]}")
        self.assertTrue(got and got[0] is not None, "admitted once the head went")

    def test_a_waiter_whose_own_file_went_writes_it_again_and_keeps_its_place(self):
        """2026-12-01: a live waiter's record was unlinked by a poll (unreadable / start mismatch); it then waited 1h43m
        behind an empty queue ("behind None work"). It re-registers with its original `at` and gets its turn."""
        head = self.waiter("red", time.time() - 10)
        said = []
        got = []
        th = threading.Thread(target=lambda: got.append(self.admit("agent", 1, wait=True, report=said.append)))
        th.start()
        mine = []
        for _ in range(100):
            mine = [p for p in glob.glob(os.path.join(A.gov_dir(), "w-*.json")) if p.endswith(f"-{os.getpid()}.json")]
            if mine:
                break
            time.sleep(0.05)
        self.assertTrue(mine, "the waiter never registered")
        at = A.read_record(mine[0])["at"]
        os.unlink(mine[0])
        A.gov_bump()
        for _ in range(100):
            if os.path.exists(mine[0]):
                break
            time.sleep(0.05)
        self.assertTrue(os.path.exists(mine[0]), "the waiter did not write its record again")
        self.assertEqual(A.read_record(mine[0])["at"], at, "it kept its place in the queue")
        head.kill()
        head.wait()
        A.gov_bump()
        th.join(10)
        self.assertTrue(got and got[0] is not None, "admitted after the head went")
        self.assertTrue(any("registered again" in m for m in said), said)

    def test_a_live_waiters_unreadable_record_is_skipped_not_deleted(self):
        """A read of a record another process is rewriting gives None; the poll skipped-and-deleted it."""
        p = os.path.join(A.gov_dir(), "w-2.000000-2.json")
        with open(p, "w") as f:
            f.write("{")  # torn
        self.assertEqual(A.gov_waiters({}), [])
        self.assertTrue(os.path.exists(p), "a fresh unreadable record was deleted")
        old = time.time() - 3600
        os.utime(p, (old, old))
        self.assertEqual(A.gov_waiters({}), [])
        self.assertFalse(os.path.exists(p), "an unreadable record an hour old stays forever")

    def test_a_live_waiter_whose_start_time_cannot_be_read_stays(self):
        """ps failing for a moment reads as an empty start time: a mismatch it cannot be sure of."""
        p = self.waiter("red", time.time() - 10)
        rec = glob.glob(os.path.join(A.gov_dir(), f"w-*-{p.pid}.json"))[0]
        d = A.read_record(rec)
        d["start"] = "Thu Jan  1 00:00:00 1970"
        A.write_json(rec, d)
        saved = A.run_cmd

        class Blank:
            stdout, returncode = "", 1

        A.run_cmd = lambda args, *a, **kw: Blank() if "lstart=" in " ".join(args) else saved(args, *a, **kw)
        try:
            self.assertEqual(len(A.gov_waiters({})), 1)
        finally:
            A.run_cmd = saved
        self.assertTrue(os.path.exists(rec))

    def test_a_dead_waiter_holds_nobody_up(self):
        p = self.waiter("red", time.time() - 10)
        p.kill()
        p.wait()
        self.assertIsNotNone(self.admit("agent"))

    def test_a_waiter_whose_pid_was_reused_holds_nobody_up(self):
        """Waiter liveness was the pid alone: a killed waiter's reused pid sat at the head until GovTimeout (2 h)."""
        A.write_json(os.path.join(A.gov_dir(), "w-1.000000-1.json"),
                     {"class": "red", "mem": 1, "label": "gone", "pid": os.getpid(), "at": time.time() - 10,
                      "start": "Thu Jan  1 00:00:00 1970"})  # this pid, but not the process that wrote it
        self.assertIsNotNone(self.admit("agent"))

    def test_the_ticket_exists_before_the_waiter_record_goes(self):
        seen = []
        real = A.os.unlink

        def unlink(p):
            if os.path.basename(p).startswith("w-"):
                seen.append(len(A.gov_tickets()))
            return real(p)
        A.os.unlink = unlink
        try:
            self.assertIsNotNone(self.admit("agent"))
        finally:
            A.os.unlink = real
        self.assertEqual(seen, [1], "the next head never sees neither")

    def server(self, name, idle, main_clone=False):
        """A kept server in sbt-warm's registry: its checkout (with an sbt-warm whose --stop ends it and frees memory)."""
        root = os.path.join(self.d, name)
        os.makedirs(os.path.join(root, "scripts"))
        if main_clone:
            os.makedirs(os.path.join(root, ".git"))
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.procs.append(p)
        stub = os.path.join(root, "scripts", "sbt-warm")
        with open(stub, "w") as f:
            f.write(f"#!/bin/sh\necho \"$*\" >> {self.d}/stops-{name}\nkill {p.pid}\necho '{json.dumps(dict(self.machine_file.fields, free_gb=30))}' > {self.machine_file.path}\n")
        os.chmod(stub, 0o755)
        state = os.environ["KINOWO_SBT_WARM_STATE"]
        os.makedirs(state, exist_ok=True)
        prefix = os.path.join(state, name)
        for ext, body in ((".root", root), (".pid", str(p.pid)), (".used", "")):
            with open(prefix + ext, "w") as f:
                f.write(body + "\n")
        os.utime(prefix + ".used", (time.time() - idle, time.time() - idle))
        return root, p

    def test_an_idle_server_is_evicted_when_the_head_waiter_needs_room(self):
        self.set_free(2)
        recent, _ = self.server("recent", idle=10)
        old, _ = self.server("old", idle=900)
        self.server("older-root", idle=3000, main_clone=True)
        t = self.admit("check", 5, wait=True)
        self.assertIsNotNone(t)
        self.assertTrue(os.path.exists(f"{self.d}/stops-old"), "the idle server unused longest was stopped")
        self.assertEqual(open(f"{self.d}/stops-old").read().strip(), "--stop --root")
        self.assertFalse(os.path.exists(f"{self.d}/stops-recent"), "one used a minute ago is not idle")
        self.assertFalse(os.path.exists(f"{self.d}/stops-older-root"), "never the root checkout's server")
        self.assertIn(f"evicted the idle sbt server of {old}", open(os.path.join(A.gov_dir(), "gov.log")).read())

    def test_a_failed_stop_is_no_eviction(self):
        """Review 2026-11-26 (D I2): gov_evict logged "evicted" and recorded idle -> evicted after `sbt-warm --stop`
        without reading its exit: a stop that failed was reported as memory freed, and admission counted on it."""
        root, p = self.server("stuck", idle=900)
        with open(os.path.join(root, "scripts", "sbt-warm"), "w") as f:
            f.write("#!/bin/sh\necho 'no server to stop' >&2\nexit 1\n")
        self.assertIsNone(A.gov_evict("room for a check", case_context().clock.time()))
        log = open(os.path.join(A.gov_dir(), "gov.log")).read()
        self.assertNotIn(f"evicted the idle sbt server of {root}", log)
        self.assertIn(f"evict {root}: sbt-warm --stop failed (exit 1): no server to stop", log)
        self.assertIsNone(p.poll(), "the server still runs")

    def test_a_server_a_call_is_running_in_is_never_evicted(self):
        self.set_free(2)
        root, _ = self.server("busy", idle=900)
        busy = os.path.join(os.environ["KINOWO_SBT_WARM_STATE"], "busy.busy")
        ready = os.path.join(self.d, "ready")
        p = subprocess.Popen([sys.executable, "-c", (
            "import fcntl, sys, time\nf = open(sys.argv[1], 'a+'); fcntl.flock(f, fcntl.LOCK_SH)\n"
            "open(sys.argv[2], 'w').close(); time.sleep(60)"), busy, ready])
        self.procs.append(p)
        while not os.path.exists(ready):
            time.sleep(0.05)
        self.assertIsNone(self.admit("check", 5))
        self.assertFalse(os.path.exists(f"{self.d}/stops-busy"))

    def test_a_shell_holds_its_ticket_on_descriptor_7(self):
        ticket = os.path.join(A.gov_dir(), "t-shell.lock")
        flag = os.path.join(self.d, "admitted")
        p = subprocess.Popen(["bash", "-c", f'exec 7>>"{ticket}"; "{sys.executable}" "{TOOL}" gov admit --fd 7 '
                                            f'--ticket "{ticket}" --class agent --label shell --pid $$ --try && '
                                            f'touch "{flag}"; while [ ! -e "{flag}.release" ]; do sleep 0.05; done'])
        self.procs.append(p)
        deadline = time.time() + 180
        while not os.path.exists(flag) and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(flag), "admitted")
        self.assertTrue(A.lock_held(ticket), "the shell holds the ticket after agentctl exits")
        self.assertEqual([t["label"] for t in A.gov_tickets()], ["shell"])
        open(f"{flag}.release", "w").close()  # the shell ends when the test says, not after a wall-clock sleep
        p.wait()
        self.assertFalse(A.lock_held(ticket), "freed when the shell ends")

    def test_status_names_tickets_and_evictable_servers(self):
        self.admit("check", 1, kind="check")
        self.server("idle1", idle=900)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            A.main(["gov", "status"])
        self.assertIn("1 admitted, 1.0/20 GB committed", out.getvalue())
        self.assertIn("evictable: idle1", out.getvalue())

    # ---------------------------------------------------------------- cores (the owner, 2026-11-18)
    def test_cores_are_charged_and_hold_work_past_the_machine_cores(self):
        """8 JVMs on 40 of 77 GB drove 18 cores to a load of 100: memory alone over-admits CPU-bound work."""
        cores = self.m.cores()  # 12, the harness's machine
        for _ in range(cores // 4):
            self.assertIsNotNone(self.admit("agent", 1, job="testUnit"))
        ok, why, on_mem = A.gov_fits("agent", 1, A.gov_tickets(), A.gov_machine(self.m, case_context().clock.time()), cores=4)
        self.assertEqual((ok, on_mem), (False, False))
        self.assertIn(f"cores: {cores} charged", why)
        self.assertIsNone(self.admit("agent", 1, job="compile"))
        self.assertIsNone(self.admit("check", 1, kind="check"), "a check is charged its hook's cores too")
        self.assertIsNotNone(self.admit("red", 1, job="testUnit"), "a red fix never waits on cores")

    def test_the_load_counts_when_it_is_above_the_charged_cores(self):
        """What holds no ticket (a browser, Xcode) is in the load; a burst not yet in the 1-min load is in the charge."""
        self.assertIsNotNone(self.admit("agent", 1, job="testUnit"))
        self.set_load(10)
        self.assertIsNone(self.admit("agent", 1, job="testUnit"), "max(4 charged, load 10) + 4 > 12")
        self.set_load(6)
        self.assertIsNotNone(self.admit("agent", 1, job="testUnit"), "max(4, 6) + 4 <= 12")
        os.environ["AGENTCTL_GOV_CPU_FACTOR"] = "2"
        self.set_load(1)
        self.assertIsNotNone(self.admit("agent", 1, job="testUnit"), "the factor scales the cap: 8 + 4 <= 24")

    def test_a_ticket_of_no_cores_never_waits_on_cores(self):
        """A kept server's keeper holds its memory; each call through it takes a cores ticket of its own."""
        for _ in range(3):
            self.admit("agent", 1, job="testUnit")
        self.assertIsNotNone(self.admit("agent", 1, job="keeper"))
        self.assertIsNotNone(self.admit("agent", 1), "no job named (a jvm-gate.sh from before cores): memory only")
        self.assertEqual(A.gov_charged(A.gov_tickets()), 12.0)

    def test_a_pool_is_granted_the_free_cores_never_the_whole_machine(self):
        """THE GRANTED WIDTH (2026-11-26: one movies run-script-tests ticket charged 17 of 18 cores at load 9.8 -- with
        nothing charged the head went whatever it asked -- and every suite waited behind it). A pool asking with a floor
        is charged what the free cores allow, at most GOV_POOL_SHARE of the machine, and the ticket's record says it."""
        self.set_load(7)  # 7 of the harness's 12 cores busy, nothing charged
        t = self.admit("agent", 1, cores=11, min_cores=1, job="script-tests")
        self.assertIsNotNone(t, "its floor fits")
        self.assertEqual(A.read_record(t.path[:-5] + ".json")["cores"], 5.0, "12 - 7 busy: the free cores")
        self.assertEqual(A.gov_charged(A.gov_tickets()), 5.0)
        self.assertIsNotNone(self.admit("agent", 1, job="compile"), "beside it there is room still: 7 + 3 <= 12")

    def test_an_idle_machine_grants_a_pool_at_most_its_share(self):
        self.set_load(0)
        t = self.admit("agent", 1, cores=11, min_cores=1, job="script-tests")
        self.assertEqual(t.rec["cores"], 6.0, "half of the 12 cores (GOV_POOL_SHARE)")
        self.assertIsNotNone(self.admit("suite", 1, cores=4, job="suite"), "a suite still fits beside it")
        fixed = self.admit("agent", 1, cores=2, job="compile")
        self.assertEqual(fixed.rec["cores"], 2.0, "a fixed ask is charged what it asked")

    def usage(self, job, cores, load1=1.0, n=3, wall=100, meter="tree"):
        for _ in range(n):
            A.gov_record_usage(job, wall, cores * wall, load1, meter=meter, machine=self.m)

    def test_two_testunits_wider_than_the_cores_are_not_both_admitted(self):
        """2026-11-25: every testUnit's ps -S measure missed its forked test JVMs (0.5 cores while the fork ran at 5),
        so the governor charged 0.5 and admitted them all: load 83 on 18 cores. Unmetered runs are not counted."""
        self.usage("testUnit", 0.5, n=10, meter="")
        self.assertEqual(A.gov_job_cores("testUnit", machine_cores=12), 4.0, "the ps -S era's runs say nothing: the default")
        self.usage("testUnit", 7.0)
        self.assertEqual(A.gov_job_cores("testUnit", machine_cores=12), 7.0, "the metered runs' p75")
        keeper = self.admit("agent", 5, job="keeper")
        self.assertIsNotNone(keeper)
        self.assertIsNotNone(self.admit("agent", 0, job="testUnit"))
        self.assertEqual(A.gov_charged(A.gov_tickets()), 7.0, "the keeper's server is charged once: its call's cores")
        self.assertIsNone(self.admit("agent", 0, job="testUnit"), "7 + 7 > 12 cores")
        self.assertIsNotNone(self.admit("agent", 5, job="keeper"), "a second server's keeper waits on no cores")

    def test_a_metered_run_is_recorded_from_the_command_line(self):
        with contextlib.redirect_stdout(io.StringIO()):
            A.main(["gov", "usage", "--job", "test", "--wall", "100", "--cpu", "600", "--load1", "1", "--meter", "tree"])
            for _ in range(2):
                A.main(["gov", "usage", "--job", "test", "--wall", "100", "--cpu", "600", "--load1", "1"])
        self.assertEqual([r["meter"] for r in A.gov_usage(A.GOV_USAGE_DAYS, A.epoch_now())], ["tree", "", ""])
        self.assertIsNone(A.gov_measured_cores("test", machine_cores=12), "one metered run is not enough")

    def test_a_jobs_cores_come_from_its_measured_uncontended_runs(self):
        self.assertEqual(A.gov_job_cores("testUnit", machine_cores=12), 4.0, "the default until measured")
        self.usage("testUnit", 6.2, n=2)
        self.assertEqual(A.gov_job_cores("testUnit", machine_cores=12), 4.0, "two runs are not enough")
        self.usage("testUnit", 1.0, load1=40, n=5)
        self.assertEqual(A.gov_job_cores("testUnit", machine_cores=12), 4.0, "a starved run (load over the cores) says nothing")
        self.usage("testUnit", 6.2, n=1)
        self.assertEqual(A.gov_job_cores("testUnit", machine_cores=12), 6.0, "p75 of the uncontended runs, to the half core")
        self.assertIsNone(A.gov_record_usage("testUnit", 5, 50, machine=self.m), "a 5 s call is not recorded")
        self.assertEqual(A.gov_job_cores("keeper", machine_cores=12), 0.0)

    def test_usage_is_recorded_from_the_command_line(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            A.main(["gov", "usage", "--job", "compile", "--wall", "100", "--cpu", "250", "--load1", "2"])
        self.assertIn("compile: 2.5 cores", out.getvalue())
        self.assertEqual([r["cores"] for r in A.gov_usage(A.GOV_USAGE_DAYS, A.epoch_now())], [2.5])

    def test_the_admission_records_cores_what_it_waited_on_and_its_end(self):
        for _ in range(3):
            self.admit("agent", 1, job="testUnit")
        import threading
        threading.Timer(0.5, self.tickets[0].release).start()
        t = self.admit("agent", 1, job="testUnit", wait=True)
        self.assertIsNotNone(t)
        rows = [json.loads(l) for l in open(os.path.join(A.gov_dir(), "admits.jsonl"))]
        mine = [r for r in rows if r.get("id") == t.rec["id"]][0]
        self.assertEqual((mine["cores"], mine["job"]), (4.0, "testUnit"))
        if mine["waited"] >= 1:
            self.assertIn("cores", mine["waited_on"], "the hold it waited on, not the None of the pass that fit")
        self.assertIn({"end", "id"}, [set(r) for r in rows], "a released ticket's end is recorded")

    def test_a_ticket_whose_holder_removed_its_lock_still_records_its_end(self):
        # 2027-01-02: govpool.give_back unlinks its .lock on release, so the sweep found the record without its lock, the
        # lock's unlink failed and the end was never written: ~90 pre-push and suite tickets a day had no duration
        rec = os.path.join(A.gov_dir(), "t-gone.json")
        A.write_json(rec, {"id": "t-gone.lock", "label": "suite", "at": 1.0, "cores": 8})
        old = os.path.getmtime(rec) - 120
        os.utime(rec, (old, old))
        self.assertEqual(A.gov_tickets(), [])
        rows = [json.loads(l) for l in open(os.path.join(A.gov_dir(), "admits.jsonl"))]
        self.assertEqual([r["id"] for r in rows if "end" in r], ["t-gone.lock"])
        self.assertFalse(os.path.exists(rec))

    def test_waited_on_names_the_hold_after_a_long_wait(self):
        for _ in range(3):
            self.admit("agent", 1, job="testUnit")
        import threading
        threading.Timer(1.3, self.tickets[0].release).start()
        t = self.admit("agent", 1, job="testUnit", wait=True)
        self.assertGreaterEqual(t.rec["waited"], 1)
        self.assertIn("cores: 12 charged", t.rec["waited_on"])

    def lane(self, waiting=()):
        page = os.path.join(self.d, "runners.json")
        A.write_json(page, {"ok": time.time(), "waiting_jobs": [{"label": json.dumps([l]), "repo": "o/r", "run": 1}
                                                                for l in waiting], "running": [], "limits": {}})
        os.environ["AGENTCTL_RUNNERS_PAGE_CACHE"] = page

    def test_a_job_the_governor_would_hold_goes_to_a_free_ci_lane(self):
        self.lane()
        self.assertEqual(A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time())[0], "local", "admitted now: runs here")
        for _ in range(3):
            self.admit("agent", 1, job="testUnit")
        where, why = A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time())
        self.assertEqual(where, "ci")
        self.assertIn("cores", why)
        self.assertEqual(A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time(), cls="red")[0], "local", "a red fix is never held")
        self.lane(waiting=["movies-measure"])
        where, why = A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time())
        self.assertEqual(where, "local")
        self.assertIn("1 job(s) already wait on movies-measure or a lane ahead of it", why)
        os.environ["AGENTCTL_RUNNERS_PAGE_CACHE"] = os.path.join(self.d, "missing.json")
        self.assertEqual(A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time())[0], "local", "an unread lane is no free lane")

    def hosted_lane(self, queued=()):
        """The page as ci-runners-page writes it: movies' own queued jobs under `hosted.queued`, beside bitcashier's
        builder queue in `waiting_jobs`."""
        page = os.path.join(self.d, "runners.json")
        A.write_json(page, {"ok": time.time(), "running": [], "limits": {},
                            "waiting_jobs": [{"label": '["self-hosted", "builder"]', "repo": "bitcashier/core", "run": 9}],
                            "hosted": {"queued": [{"labels": labels, "label": json.dumps(labels), "status": "queued",
                                                   "repo": "pawelkrupinski/movies", "run": 1} for labels in queued]}})
        os.environ["AGENTCTL_RUNNERS_PAGE_CACHE"] = page

    def test_movies_own_queued_jobs_hold_the_measure_lane(self):
        # Picturehouse lane, 2026-12-03: `testUnit` routed at 08:58 to a lane read as free ("no job waits on
        # movies-measure") whose plan job then queued until 10:52 -- movies' queue is `hosted.queued`, never read.
        for _ in range(3):
            self.admit("agent", 1, job="testUnit")
        self.hosted_lane(queued=[["movies-measure"]])
        where, why = A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time())
        self.assertEqual(where, "local", why)
        self.assertIn("1 job(s) already wait on movies-measure or a lane ahead of it", why)
        self.hosted_lane(queued=[["movies-check", "movies-run-7"]])
        self.assertEqual(A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time())[0], "local", "a queued landing check starts first")
        self.hosted_lane(queued=[["movies-explore"], ["movies-consumer"]])
        self.assertEqual(A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time())[0], "ci", "lanes below movies-measure do not hold it")

    def test_a_waiter_ahead_routes_a_job_to_a_free_lane_too(self):
        self.lane()
        self.waiter("agent", time.time() - 10)
        self.assertEqual(A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time())[0], "ci")
        self.assertEqual(A.gov_route("testUnit", machine=self.m, now_=case_context().clock.time(), cls="check")[0], "local", "a check goes before a waiting agent")

    def test_route_from_the_command_line_exits_0_for_ci(self):
        self.lane()
        for _ in range(3):
            self.admit("agent", 1, job="testUnit")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = A.main(["gov", "route", "--job", "testUnit"])
        self.assertEqual(rc, 0)
        self.assertTrue(out.getvalue().startswith("ci: "))

    def test_the_replay_keeps_a_burst_under_the_cap(self):
        """05:46Z on 2026-11-18: six waiters admitted within 7 s the moment the lagging load dipped."""
        t0 = 1_000_000.0
        rows = [{"class": "agent", "label": "identity-what-if", "kind": "job", "at": t0 + i, "waited": 600, "id": f"t{i}"}
                for i in range(6)]
        rows.append({"end": t0 + 300, "id": "t0"})
        res = A.gov_replay(rows, 12, t0 + 10, hold=1800)
        self.assertEqual(len(res["old"]), 6)
        self.assertEqual(res["old_peak"], 24.0)
        self.assertEqual(len(res["new"]), 3, "12 cores hold three 4-core what-ifs")
        self.assertEqual(len(res["waiting"]), 2, "the first ended after 300 s (its end record), so a fourth went in")
        self.assertLessEqual(res["new_peak"], 12.0)

    def test_probe_names_the_features_a_caller_in_another_repository_reads(self):
        """movies' jvm-gate.sh grepped gov.py for `def cmd_gov`; a module split moved it and movies took no ticket for
        three days (2026-11-22..25). The probe is the contract: a stable line, never agentctl's source."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(A.main(["gov", "probe"]), 0)
        self.assertEqual(out.getvalue(), "agentctl governor: admit cores route width grant\n")

    def test_status_names_each_tickets_job_and_the_cores_outside_any_ticket(self):
        self.admit("agent", 1, job="testUnit")
        self.machine_file.update(busy=9.0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            A.main(["gov", "status"])
        self.assertRegex(out.getvalue(), r"agent +1\.0 GB +4 cores +testUnit +test agent +pid \d+")
        self.assertIn("outside any ticket: 5.0 of 9.0 busy cores", out.getvalue())

    def test_a_checks_hook_runs_its_fanouts_at_the_checks_width(self):
        slot = A.Slot("lane x", machine=self.m)
        slot.ticket = self.admit("check", 1, kind="check")
        env = slot.env({"PATH": "/bin"})
        self.assertEqual(env["AGENTCTL_GOV_WIDTH"], "4", "the check's charged cores: a fan-out in its hook rides them")
        self.assertEqual(env["KINOWO_GOV_CPU_HELD"], "1")

    def test_status_shows_the_charged_cores(self):
        self.admit("agent", 1, job="testUnit")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            A.main(["gov", "status"])
        self.assertIn("4/12 cores charged", out.getvalue())




class MachineCpuTest(unittest.TestCase):
    """2026-11-22: top read 0.24% idle (44% user, 56% sys), load 131-150 on 18 cores, and `gov status` said "pressure:
    none [... load 6.1/18 cores]": gov_busy_cores summed ps's %CPU, a decaying per-process average that misses kernel
    time and the fork/exec churn (run-script-tests trees, git, fake repos) that was burning the CPU. The busy cores are
    the whole machine's CPU ticks now -- user + sys + nice over a delta -- and a saturated CPU with an overfull run
    queue is pressure."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.saved = {k: os.environ.get(k) for k in ("AGENTCTL_GOV_DIR", "AGENTCTL_MACHINE", "AGENTCTL_LAPTOP_PRESSURE")}
        for k in self.saved:
            os.environ.pop(k, None)
        os.environ["AGENTCTL_GOV_DIR"] = self.d

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def ticks(self, *samples):
        it = iter(samples)
        return lambda: next(it)

    def test_a_cpu_all_user_and_sys_reads_every_core_busy(self):
        busy = A.machine_busy_cores(18, read=self.ticks((1000, 5000), (1000 + 1800, 5000 + 1800)), sleep=lambda s: None)
        self.assertAlmostEqual(busy, 18.0)
        half = A.machine_busy_cores(18, read=self.ticks((0, 0), (900, 1800)), sleep=lambda s: None,
                                    state=os.path.join(self.d, "other.json"))
        self.assertAlmostEqual(half, 9.0)

    def test_a_saturated_machine_with_an_overfull_run_queue_is_pressure(self):
        r = {"free_pct": 80, "level": 1, "swap_mb": 0, "load1": 18.0, "cores": 18, "runq": 131.0,
             "swap_growth_mb": None, "swap_span": 0}
        why = A.laptop_pressure(r)
        self.assertIsNotNone(why, "100% user+sys with load 131 on 18 cores read as no pressure")
        self.assertIn("CPU saturated", why)
        self.assertIsNone(A.laptop_pressure(dict(r, runq=20.0)), "busy but not oversubscribed: no pressure")
        self.assertIsNone(A.laptop_pressure(dict(r, load1=8.0)), "threads waiting while cores idle: no pressure")

    def test_a_sustained_run_queue_alone_is_pressure_and_the_status_line_shows_both(self):
        r = {"free_pct": 80, "level": 1, "swap_mb": 0, "load1": 17.0, "cores": 18, "runq": 100.0, "runq5": 118.0,
             "swap_growth_mb": None, "swap_span": 0}
        self.assertIn("run queue 100", A.laptop_pressure(r))
        self.assertIsNone(A.laptop_pressure(dict(r, runq5=20.0)), "a burst: no pressure")
        self.assertIsNone(A.laptop_pressure(dict(r, runq=46.0, runq5=46.0)), "2.6x: the 2026-11-19 case stays no pressure")
        line = A.pressure_summary(r)
        self.assertIn("busy 17.0/18 cores", line)
        self.assertIn("load 100/18 (run queue", line)

    def test_the_governor_reads_a_saturated_machine_as_starved(self):
        # an 18-core machine all busy -- never the runner's own core count (a 2-core GitHub runner read as `spare`)
        cap = A.gov_capacity([], A.gov_machine(fixed_machine(cores=18, busy=18.0), case_context().clock.time()))
        self.assertEqual((cap["state"], cap["measured"]), ("starved", 18.0))

if __name__ == "__main__":
    unittest.main()
