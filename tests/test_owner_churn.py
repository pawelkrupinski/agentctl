"""THE OWNERS CHURNED (2026-11-03): `red status -v` read "owner convergence: ALIVE, turn 1, 22 restart(s)", "owner
main-tests: 11 restart(s)", "owner infra: ended: STOPPED: the owner's heartbeat lease was lost"; convergence red
8fbdbe0d5a86 went "lease expired" / "STALLED: no progress (transcript, worktree) for 30 min" every 15-30 min and took
~8 h through several owners. Four causes, one test class each:
  - the progress mark saw the transcript and the worktree only: a sub-agent's transcript, a command's output and the job
    directory (a bisect's log, a measure collector) moved nothing, nor did a background task of a `working` session;
  - the red leases renewed only on a new mark, with a 15 min TTL under a 30 min stall budget: they lapsed under a turn
    the wrapper still judged at work;
  - a restart stopped the session mid-turn and started it over (turn 0, the fresh task prompt);
  - the laptop asleep or the store's tunnel down lapsed every laptop lease at once (the store's clock ran on);
and the holder's worktree read "?" with an empty "with" list."""
import contextlib, json, os, signal, subprocess, sys, time, types, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from test_owner import OwnerBase, FAM  # noqa: E402
from fake_clock import FakeClock  # noqa: E402
from test_phase2 import Phase2Base  # noqa: E402


class SessionActivityTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = {k: os.environ.get(k) for k in ("AGENTCTL_CLAUDE_TMP", "AGENTCTL_CLAUDE_JOBS")}
        os.environ.update(AGENTCTL_CLAUDE_TMP=os.path.join(self.tmp.name, "ctmp"),
                          AGENTCTL_CLAUDE_JOBS=os.path.join(self.tmp.name, "jobs"))
        self.sid = "f3a6d061-0c89-40f3-b8a8-364c1029a1cc"
        proj = os.path.join(self.tmp.name, "projects", "-Users-pawel-projects-movies-wt-owner-convergence")
        os.makedirs(proj)
        self.transcript = os.path.join(proj, f"{self.sid}.jsonl")
        open(self.transcript, "w").write("{}\n")
        self.wt = os.path.join(self.tmp.name, "wt")
        os.makedirs(self.wt)

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.tmp.cleanup()

    def mark(self):
        return A.fixer_mark({"log": self.transcript, "bg_id": self.sid[:8]}, self.wt)

    def grow(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            f.write("x" * 100 + "\n")

    def test_a_sub_agents_transcript_growing_is_progress(self):
        before = self.mark()
        self.grow(os.path.join(self.transcript[:-6], "subagents", "agent-aec915cc226ebd749.jsonl"))
        self.assertNotEqual(self.mark(), before)

    def test_a_bisect_writing_under_the_job_dir_is_progress(self):
        """22:28 on 2026-11-03: $CLAUDE_JOB_DIR/tmp/bisect.log grew every few seconds, the transcript did not."""
        before = self.mark()
        self.grow(os.path.join(self.tmp.name, "jobs", self.sid[:8], "tmp", "bisect.log"))
        self.assertNotEqual(self.mark(), before)

    def test_a_commands_output_growing_is_progress(self):
        before = self.mark()
        self.grow(os.path.join(self.tmp.name, "ctmp", "-Users-pawel-projects-movies-wt-owner-convergence", self.sid,
                               "tasks", "baw73ff9f.output"))
        self.assertNotEqual(self.mark(), before)

    def test_a_working_session_waiting_on_its_own_background_task_is_at_work(self):
        """09:16-09:51 on 2026-11-03: the owner backgrounded its CI measure, its row read `working`: STALLED at 30 min."""
        with open(self.transcript, "a") as f:
            f.write(json.dumps({"type": "user", "message": {"content": [
                {"type": "tool_result", "content": "Command running in background with ID: bofwiys7j."}]}}) + "\n")
        ent = {"id": "f3a6d061", "state": "working", "status": "busy", "pid": os.getpid()}
        a, b = A.bg_wait_mark(ent, self.transcript, 1000, 60), A.bg_wait_mark(ent, self.transcript, 1061, 60)
        self.assertTrue(a and b and a != b, (a, b))
        self.assertEqual(A.bg_wait_mark({**ent, "state": "done"}, self.transcript, 1000, 60), "", "an ended turn")


class OwnerLeaseRenewTest(OwnerBase):
    def test_a_quiet_turn_inside_its_stall_budget_keeps_its_reds_leases_renewed(self):
        os.environ["FAKE_CLAUDE_SLEEP"] = "60"  # the session works without a word: its transcript does not move
        self.addCleanup(os.environ.__setitem__, "FAKE_CLAUDE_SLEEP", "0")
        self.tick(dispatch=True)
        name = A.red_lease(self.only()["data"]["key"])
        self.assertTrue(self.wait(lambda: self.rec().get("in_turn") and self.rec().get("bg_id")))
        time.sleep(1.0)
        first = self.st.get(name)["renewed_at"]
        self.assertTrue(self.wait(lambda: self.st.get(name)["renewed_at"] > first + 0.5, limit=5),
                        "renewed by the wrapper's beat while the turn is not stalled")

    def test_the_holders_worktree_is_recorded_on_its_reds_and_shown(self):
        os.environ["FAKE_CLAUDE_SLEEP"] = "60"
        self.addCleanup(os.environ.__setitem__, "FAKE_CLAUDE_SLEEP", "0")
        self.tick(dispatch=True)
        it = self.only()
        name = A.red_lease(it["data"]["key"])
        self.assertTrue(self.wait(lambda: self.rec().get("worktree")))
        wt = self.rec()["worktree"]
        self.assertTrue(self.wait(lambda: A.lease_meta(self.st.get(name)).get("worktree") == wt),
                        A.lease_meta(self.st.get(name)))
        self.tick()  # the reconciler reads the red leased
        text, _short = A.red_view_state(self.st, self.only(), A.epoch_now())
        self.assertIn(wt.replace(A.HOME, "~"), text)
        self.assertNotIn("(?,", text)
        self.assertNotIn("with ]", text)


class OwnerRestartTest(OwnerBase):
    def kill_wrapper(self):
        first = self.rec()
        os.kill(first["pid"], signal.SIGKILL)  # it dies: no release, its leases lapse
        self.wait(lambda: not A.pid_alive(first["pid"]) or os.waitpid(first["pid"], os.WNOHANG)[0])
        c = self.st.db()
        c.execute("UPDATE leases SET expires_at=? WHERE holder=?", (self.t[0] - 1, A.owner_holder(FAM)))
        c.close()
        self.tick(dispatch=True, advance=1)   # the red's lease lapsed: offered again
        self.tick(dispatch=True, advance=1)   # ...and its owner, dead, started again
        self.assertTrue(self.wait(lambda: self.rec().get("pid") not in (None, first["pid"])))
        return first

    def launches(self):
        return sorted(f for f in os.listdir(os.environ["FAKE_CLAUDE_OUT"]) if f.endswith(".json"))

    def test_a_restart_adopts_the_session_still_at_work_never_stops_it(self):
        os.environ["FAKE_CLAUDE_SLEEP"] = "60"
        self.addCleanup(os.environ.__setitem__, "FAKE_CLAUDE_SLEEP", "0")
        self.tick(dispatch=True)
        ok = self.wait(lambda: self.rec().get("session") and self.rec().get("bg_id"))
        self.assertTrue(ok, self.owner_log())  # a failure says what the wrapper did, from its own log
        launched = self.launches()
        [s0] = [s for s in self.sessions() if s["id"] == self.rec()["bg_id"]]
        first = self.kill_wrapper()
        self.assertTrue(self.wait(lambda: self.rec().get("bg_id") == first["bg_id"] and self.rec().get("in_turn")),
                        self.rec())
        self.assertEqual(self.launches(), launched, "no new launch: the same session goes on")
        [s] = [s for s in self.sessions() if s["id"] == first["bg_id"]]
        self.assertFalse(s.get("stopped"), "never stopped mid-turn")
        self.assertEqual(s.get("pid"), s0.get("pid"), "the same process: its work in flight goes on")
        self.assertNotIn("--resume", self.argv_of(first["session"]), "never started over")
        self.assertEqual(self.rec()["turn"], first["turn"], "the turn goes on, never reset")

    def test_a_restart_resumes_the_session_told_to_continue_never_start_over(self):
        os.environ["FAKE_CLAUDE_SLEEP"] = "60"
        self.addCleanup(os.environ.__setitem__, "FAKE_CLAUDE_SLEEP", "0")
        self.tick(dispatch=True)
        self.assertTrue(self.wait(lambda: self.rec().get("session") and self.rec().get("bg_id")))
        sid, bid = self.rec()["session"], self.rec()["bg_id"]
        subprocess.run([os.environ["AGENTCTL_CLAUDE"], "stop", bid], capture_output=True)  # its session is gone too
        self.kill_wrapper()
        self.assertTrue(self.wait(lambda: "--resume" in self.argv_of(sid)))
        argv = self.argv_of(sid)
        self.assertEqual(argv[argv.index("--resume") + 1], sid)
        self.assertIn("RESUMED AFTER A RESTART, NEVER START OVER", argv[argv.index("--bg") + 1])
        self.assertTrue(self.wait(lambda: self.rec().get("turn") == 2), "the turn count goes on (1, then 2)")


    def test_a_lost_heartbeat_hands_the_turn_to_the_next_owner_never_stops_it(self):
        """2026-11-19 05:06:52Z: outside-gate's heartbeat was revoked mid-turn; its wrapper stopped the session at work
        on Alert backtest (ORPHANED ... its wrapper ended) and the next owner started that turn over. A wrapper whose
        heartbeat is lost leaves its turn's session running: the next owner adopts it (A RESTART ADOPTS A SESSION
        STILL AT WORK), and its stop line says why the lease was lost."""
        os.environ["FAKE_CLAUDE_SLEEP"] = "60"
        self.addCleanup(os.environ.__setitem__, "FAKE_CLAUDE_SLEEP", "0")
        self.tick(dispatch=True)
        self.assertTrue(self.wait(lambda: self.rec().get("session") and self.rec().get("bg_id")
                                  and self.rec().get("in_turn")))
        first = self.rec()
        launched = self.launches()
        self.assertTrue(self.st.revoke(A.owner_lease(FAM), "ORPHANED: judged by another machine"))
        self.assertTrue(self.wait(lambda: self.rec().get("ended")), self.rec())
        self.assertEqual(self.rec()["verdict"],
                         "STOPPED: the owner's heartbeat lease was lost (ORPHANED: judged by another machine)")
        [s] = [s for s in self.sessions() if s["id"] == first["bg_id"]]
        self.assertFalse(s.get("stopped"), "the turn's session goes on for the next owner")
        for _ in range(3):
            self.tick(dispatch=True, advance=1)
            if self.rec().get("pid") not in (None, first["pid"]):
                break
        self.assertTrue(self.wait(lambda: self.rec().get("pid") not in (None, first["pid"])
                                  and self.rec().get("bg_id") == first["bg_id"] and self.rec().get("in_turn")),
                        self.rec())
        self.assertEqual(self.launches(), launched, "adopted: no new launch, never started over")

class LeaseClockPauseTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.t = [1_000_000.0]
        self.st = A.Store(path=os.path.join(self.tmp.name, "store.db"), clock=lambda: self.t[0])

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_silent_laptops_leases_are_paused_and_resume_on_its_next_contact(self):
        self.st.contact("laptop")
        hb = self.st.acquire("owner/convergence", "laptop:owner:convergence", 900, 7 * 86400, progress="beat 0")
        self.t[0] += 3600  # the laptop asleep, or the tunnel down, for an hour
        self.assertTrue(A.lease_is_live(self.st.get("owner/convergence"), self.t[0]), "paused, never lapsed")
        self.assertIn("held", self.st.acquire("owner/convergence", "laptop:owner:convergence", 900, 3600),
                      "nobody takes a paused lease")
        self.assertTrue(self.st.contact("laptop") > 3000)  # it is back
        self.assertEqual(self.st.renew("owner/convergence", hb["epoch"], hb["secret"], "beat 1", 900), "ok")

    def test_a_laptop_still_talking_pauses_nothing(self):
        self.st.contact("laptop")
        self.st.acquire("red/k", "laptop:owner:convergence", 900, 3600, progress="p")
        for _ in range(20):  # its sync loop beats every minute; the lease's own holder is dead
            self.t[0] += 60
            self.st.contact("laptop")
        self.assertFalse(A.lease_is_live(self.st.get("red/k"), self.t[0]))

    def test_a_lease_of_a_machine_that_never_made_contact_lapses_as_before(self):
        self.st.acquire("red/k", "ci-runner:x", 900, 3600, progress="p")
        self.t[0] += 3600
        self.assertFalse(A.lease_is_live(self.st.get("red/k"), self.t[0]))

    def test_a_pause_is_bounded(self):
        self.st.contact("laptop")
        self.st.acquire("red/k", "laptop:fixer:x", 900, 30 * 86400, progress="p")
        self.t[0] += A.CONTACT_PAUSE_MAX + 3600
        self.assertFalse(A.lease_is_live(self.st.get("red/k"), self.t[0]))


class ContactOverTheApiTest(Phase2Base):
    def test_the_laptops_store_calls_say_which_machine_they_are(self):
        A.RemoteStore(self.url, "tok-pawel", machine="laptop", clock=A.epoch_now).get("owner/convergence")
        self.assertIsNotNone(self.st.meta_get("contact:laptop"))

    def test_the_tests_fixed_machine_is_never_a_machine_the_calls_speak_for(self):
        """$AGENTCTL_MACHINE is ONE thing, the tests' fixed machine (JSON, machine.machine_probe): the harness sets it in
        every test, and a store call spoke for a machine named by that JSON."""
        self.assertTrue(os.environ.get("AGENTCTL_MACHINE", "").startswith("{"), "the harness's fixed machine")
        self.assertNotIn("{", A.contact_machine() or "")
        self.assertNotIn("{", self.remote._headers().get("X-Agentctl-Machine", ""))


if __name__ == "__main__":
    unittest.main()


class LostHeartbeatVerdictTest(OwnerBase):
    """Issue 20261116T162652-930aa9: an owner turn ended `DIAGNOSED: ...` around a lost heartbeat and the verdict never
    reached the red (it stayed 'offered (ESCALATED)', the same diagnosis offered again)."""

    def test_a_diagnosed_turn_that_ends_after_the_heartbeat_was_lost_still_reaches_its_red(self):
        os.environ.update(FAKE_CLAUDE_SLEEP="3", FAKE_CLAUDE_RESULT="DIAGNOSED: a runner capacity cause; durable fix: none")
        self.addCleanup(os.environ.__setitem__, "FAKE_CLAUDE_SLEEP", "0")
        self.addCleanup(os.environ.pop, "FAKE_CLAUDE_RESULT", None)
        self.tick(dispatch=True)
        key = self.only()["data"]["key"]
        self.assertTrue(self.wait(lambda: self.rec().get("in_turn")))
        self.assertTrue(self.st.revoke(A.owner_lease(FAM), "ORPHANED: judged by another machine"))
        self.assertTrue(self.wait(lambda: self.rec().get("ended")), self.rec())
        self.assertTrue(self.wait(lambda: self.rec().get("handed_turn")), self.owner_log())  # handed over, not stopped
        # the session ends with its DIAGNOSED verdict (FAKE_CLAUDE_SLEEP): waited for by its transcript's final answer
        self.assertTrue(self.wait(lambda: "DIAGNOSED" in str(A.bg_turn(self.rec().get("transcript") or "")["final"])),
                        self.owner_log())
        # THE NEXT OWNER RUNS HERE (the process launch is the seam, 2026-11-22): the dispatcher's `red owner` wrapper
        # is run in this process, once, with the environment and worktree it would have been started with, and stopped
        # by a RED-STOP.md after its first pass -- what is asserted is what it does with the handed turn's verdict,
        # never how long two agentctl process starts take (they took over 40 s at load average 60, 2026-11-22)
        runs = self.next_owner_inline()
        self.tick(dispatch=True, advance=1)
        self.assertEqual(len(runs), 1, "the next owner was started, here")
        self.tick(advance=1)
        d = self.reds()[key]["data"]
        self.assertIn("DIAGNOSED", " | ".join(str(h.get("outcome")) for h in d.get("history") or []) + str(d.get("diagnosis")),
                      f"the turn's DIAGNOSED verdict reached the red: {d.get('history')!r}\n{self.owner_log()}")

    def next_owner_inline(self):
        """spawn_detached for the next `red owner` wrapper: run in this process, its first pass then RED-STOP."""
        real, runs = A.spawn_detached, []

        def inline(argv, **kw):
            if argv[2:4] != ["red", "owner"]:
                return real(argv, **kw)
            runs.append(argv)
            env, cwd = dict(os.environ), os.getcwd()
            with open(os.path.join(kw["cwd"], "RED-STOP.md"), "w") as f:
                f.write("STOP: the test's inline owner ends after its first pass\n")
            os.environ.clear()
            os.environ.update(kw["env"])
            os.chdir(kw["cwd"])
            try:
                with contextlib.redirect_stdout(kw["stdout"]):
                    A.main(argv[2:], clock=FakeClock())
            except SystemExit:
                pass
            finally:
                os.chdir(cwd)
                os.environ.clear()
                os.environ.update(env)
            return types.SimpleNamespace(pid=os.getpid())
        A.spawn_detached = inline
        self.addCleanup(setattr, A, "spawn_detached", real)
        return runs


class LongVerdictTest(OwnerBase):
    """Issue 20261101T082701-ab1154: a long cause before `; decide:` hides the decision when the stored verdict is cut
    (the lease outcome is what red_decision_needed parses; owner.release and the fixer wrapper cut it at 600)."""

    def test_a_long_diagnosis_keeps_its_decide_clause_in_the_outcome_the_red_parses(self):
        cause = "DIAGNOSED: " + "the runner pool saturates under load because of a long chain of causes; " * 10
        verdict = cause + "decide[deploy]: re-pin ci-runner's scheduler and deploy it"
        self.assertGreater(len(cause), 600)
        os.environ["FAKE_CLAUDE_RESULT"] = verdict
        self.addCleanup(os.environ.pop, "FAKE_CLAUDE_RESULT", None)
        self.tick(dispatch=True)
        row = self.st.get(A.red_lease(self.only()["data"]["key"]))
        self.assertTrue(self.wait(lambda: str(A.lease_meta(self.st.get(row["name"])).get("outcome") or "")
                                  .startswith("DIAGNOSED")))
        outcome = str(A.lease_meta(self.st.get(row["name"])).get("outcome"))
        self.assertIsNotNone(A.decide_clause(outcome), f"the decision survives the stored outcome ({len(outcome)} chars)")
        self.assertTrue(outcome.endswith("decide[deploy]: re-pin ci-runner's scheduler and deploy it"), outcome)
        gave = "GAVE UP: " + "x " * 400 + "decide[deploy]: do it"
        self.assertEqual(A.decide_clause(A.verdict_cut(gave)).words, "do it")
