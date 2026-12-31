"""A job GitHub never gave a runner (Tool self-tests #750, #771, #775: macOS arm64 capacity; 2026-12-02, issue
20261202T010121-9265dc) is INFRA with nothing tested: no red and no fixer, its job rerun (again when the rerun is lost too, RERUNS_PER_RUN times a run), and ONE owner-visible
notice when it keeps happening. Detected from the job (no step ran) and GitHub's own annotation, never a log grep."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from fake_probes import registry  # noqa: E402
from test_red import run  # noqa: E402
from test_reds import RedsBase  # noqa: E402

O_R = "pawelkrupinski/movies"
LOST = ("The self-hosted runner lost communication with the server. Verify the machine is running and has a healthy "
        "network connection. Anything in your workflow that terminates the runner process, starves it for CPU/Memory, or "
        "blocks its network access can cause this error.")
SHUTDOWN = "The runner has received a shutdown signal. This can happen when the runner service is stopped."
NO_RUNNER = "The job was not acquired by Runner of type hosted even after multiple attempts"
WF = "Tool self-tests"
JOB = "script self-tests (macOS bash 3.2)"


class FakeRerunner:
    def __init__(self, refuse=None):
        self.started, self.refuse = [], refuse

    def rerun(self, o_r, job_id):
        self.started.append((o_r, job_id))
        if self.refuse:
            raise RuntimeError(self.refuse)

    def runner_name(self, o_r, job_id):
        return "ci-runner-check-2"


class FakeRuns:
    """Each run's jobs: the lost one and a plan; main's failed-run listing: `failed` (none by default)."""

    def __init__(self, failed=()):
        self.failed = list(failed)

    def listed(self, o_r, *filters, limit, fields=None):
        return list(self.failed)

    def run_jobs(self, o_r, rid):
        return [{"name": JOB, "databaseId": 900 + rid % 100, "conclusion": "cancelled", "steps": []},
                {"name": "plan", "databaseId": 1, "conclusion": "success", "steps": []}]


class Inbox:
    def __init__(self):
        self.lines = []

    def write(self, command, verdict, verdicts, tail, exit_code, **kw):
        self.lines.append(verdict)


class ClassifyTest(unittest.TestCase):
    def test_a_job_with_no_step_run_and_githubs_no_runner_annotation_is_capacity_not_infra_or_test(self):
        kind, why = A.classify_job({"steps": []}, [NO_RUNNER])
        self.assertEqual(kind, "capacity", why)

    def test_the_same_words_after_a_step_ran_are_not_capacity(self):
        steps = [{"name": "Run tests", "conclusion": "failure"}]
        self.assertNotEqual(A.classify_job({"steps": steps}, [NO_RUNNER])[0], "capacity")

    def test_a_run_whose_only_failure_is_capacity_is_no_red(self):
        self.assertTrue(A.sigs_no_verdict([{"job": JOB, "kind": "capacity"}]))
        self.assertTrue(A.sigs_no_verdict([{"job": JOB, "kind": "capacity"}, {"job": "v", "kind": "incomplete"}]))
        self.assertFalse(A.sigs_no_verdict([{"job": JOB, "kind": "capacity"}, {"job": "t", "kind": "test"}]))
        self.assertFalse(A.sigs_no_verdict([]))
        units = A.red_units(O_R, WF, {"number": 9}, [], [{"job": JOB, "kind": "capacity", "line": NO_RUNNER, "sig": "x"},
                                                       {"job": "t", "kind": "test", "line": "boom", "sig": "y"}], False, now=A.epoch_now())
        self.assertEqual([u["job"] for u in units], ["t"])


class RunnerLostClassifyTest(unittest.TestCase):
    """2026-12-02: movies precommit-check run 46893380023, job `check (rest)`: GitHub's annotation was the whole record."""

    def test_the_runner_losing_its_server_is_its_own_kind_not_a_test_failure(self):
        steps = [{"name": "Run the hook", "conclusion": "cancelled"}]
        for said in (LOST, SHUTDOWN):
            kind, why = A.classify_job({"steps": steps}, [said])
            self.assertEqual(kind, "runner-lost", why)

    def test_a_failing_test_beside_the_words_is_still_the_changes(self):
        steps = [{"name": "Run the hook", "conclusion": "failure"}]
        self.assertEqual(A.classify_job({"steps": steps}, ["[info] - a *** FAILED ***", LOST])[0], "test")

    def test_a_run_whose_only_failure_is_a_lost_runner_is_no_red(self):
        self.assertTrue(A.sigs_no_verdict([{"job": JOB, "kind": "runner-lost"}]))
        self.assertFalse(A.sigs_no_verdict([{"job": JOB, "kind": "runner-lost"}, {"job": "t", "kind": "test"}]))


class DecisionTest(unittest.TestCase):
    """PURE: the history in, the history out; no clock, no forge."""

    def step(self, history, run, at, limit=3):
        d = A.decide_capacity(history, run, f"{run}@{at}", limit)
        return d, d.history

    def test_the_first_loss_of_a_run_reruns_it_once_and_a_repeat_of_the_same_observation_does_nothing(self):
        d, h = self.step(A.CapacityHistory(), 1, "t1")
        self.assertEqual((d.rerun, d.notice), (True, False))
        d2 = A.decide_capacity(h, 1, "1@t1")
        self.assertEqual((d2.rerun, d2.notice, d2.history), (False, False, h))

    def test_a_rerun_lost_again_is_rerun_again_and_the_third_observation_in_a_row_notices_once(self):
        _, h = self.step(A.CapacityHistory(), 1, "t1")
        d, h = self.step(h, 1, "t2")  # the same run's rerun, lost again: rerun again, nothing was tested
        self.assertEqual((d.rerun, d.notice), (True, False))
        d, h = self.step(h, 2, "t3")  # the next run, lost
        self.assertEqual((d.rerun, d.notice), (True, True))
        d, h = self.step(h, 3, "t4")
        self.assertEqual((d.rerun, d.notice), (True, False), "told once per streak")

    def test_one_run_lost_on_every_rerun_stops_after_its_reruns_and_is_told_iOS_607(self):
        """iOS #607 (2026-12-29): one run, its ui-tests lost on the first try and on the one rerun, and no new run came
        for two days -- the workflow sat red with nothing tested and no one told. Now: rerun until its reruns are spent,
        then the notice (streak limit set high, so only the spent reruns can raise it)."""
        h, reruns = A.CapacityHistory(), []
        for i in range(1, 7):
            d = A.decide_capacity(h, 607, f"607@t{i}", limit=99, reruns=4)
            reruns.append(d.rerun)
            h = d.history
            if d.notice:
                break
        self.assertEqual(reruns, [True, True, True, True, False])
        self.assertTrue(h.noticed)


class PassTest(unittest.TestCase):
    def setUp(self):
        os.environ["AGENTCTL_REDS_DIR"] = tempfile.mkdtemp()
        self.addCleanup(os.environ.pop, "AGENTCTL_REDS_DIR", None)
        self.rerunner, self.inbox = FakeRerunner(), Inbox()

    def snap(self, rid, conclusion="failure", at="t"):
        return {"gate": [{"name": WF, "decided": {"databaseId": rid, "number": rid, "conclusion": conclusion, "updatedAt": at,
                                                  "headSha": "a" * 40}}]}

    def lost(self, rid):
        A.save_run_sigs(O_R, {"databaseId": rid, "number": rid, "headSha": "a" * 40}, WF, [(JOB, "capacity", NO_RUNNER)])

    def run_pass(self, snap):
        return A.capacity_pass(O_R, snap, runs=FakeRuns(), rerunner=self.rerunner, inbox=self.inbox, now=A.epoch_now())

    def test_a_capacity_lost_run_has_only_its_lost_job_rerun_once_however_often_it_is_read(self):
        self.lost(50)
        said = self.run_pass(self.snap(50))
        self.assertEqual(self.rerunner.started, [(O_R, 950)])
        self.assertIn("rerun (nothing was tested)", said[0])
        self.run_pass(self.snap(50))
        self.assertEqual(len(self.rerunner.started), 1)

    def test_three_lost_runs_in_a_row_say_it_to_the_owner_once_and_a_run_that_ran_ends_the_streak(self):
        for rid in (50, 51, 52):
            self.lost(rid)
            self.run_pass(self.snap(rid))
        self.assertEqual(len(self.inbox.lines), 1)
        self.assertIn("RUNNER CAPACITY", self.inbox.lines[0])
        self.assertIn(WF, self.inbox.lines[0])
        self.run_pass(self.snap(53, "success"))
        for rid in (54, 55):
            self.lost(rid)
            self.run_pass(self.snap(rid))
        self.assertEqual(len(self.inbox.lines), 1, "two after a green are no streak")

    def test_the_same_run_lost_again_after_its_rerun_is_rerun_again_then_told_when_its_reruns_are_spent(self):
        self.lost(607)
        for at in ("t1", "t2", "t3", "t4", "t5"):
            self.run_pass(self.snap(607, at=at))
        self.assertEqual(len(self.rerunner.started), A.RERUNS_PER_RUN)
        self.assertEqual(len(self.inbox.lines), 1)
        self.assertIn(f"rerun up to {A.RERUNS_PER_RUN} times", self.inbox.lines[0])

    def test_a_refused_rerun_is_said_and_a_real_failure_is_left_to_the_red_path(self):
        self.rerunner.refuse = "HTTP 403"
        self.lost(60)
        self.assertIn("rerun refused (HTTP 403)", self.run_pass(self.snap(60))[0])
        A.save_run_sigs(O_R, {"databaseId": 61, "number": 61, "headSha": "a" * 40}, WF, [("t", "test", "boom")])
        before = len(self.rerunner.started)
        self.assertEqual(self.run_pass(self.snap(61)), [])
        self.assertEqual(len(self.rerunner.started), before)


class OutsidePassTest(PassTest):
    """A workflow outside the gate (Tool self-tests #967) gets the whole pass of a gate one (every inherited test, on outside rows)."""

    def snap(self, rid, conclusion="failure", at="t"):
        return {"gate": [], "outside": super().snap(rid, conclusion, at)["gate"]}

    def test_an_outside_capacity_only_run_is_rerun_once_and_not_again_on_the_next_tick(self):
        self.lost(967)
        said = self.run_pass(self.snap(967))
        self.assertEqual(len(self.rerunner.started), 1)
        self.assertIn("rerun (nothing was tested)", said[0])
        self.assertEqual(self.run_pass(self.snap(967)), [])
        self.assertEqual(len(self.rerunner.started), 1)


class RunnerLostPassTest(PassTest):
    """The same pass for a job whose runner was lost: rerun, one RUNNER LOST notice naming the runner at the third."""

    def lost(self, rid):
        A.save_run_sigs(O_R, {"databaseId": rid, "number": rid, "headSha": "a" * 40}, WF, [(JOB, "runner-lost", LOST)])

    def test_a_runner_lost_run_has_its_job_rerun_once_and_three_in_a_row_notice_once_naming_the_runner(self):
        said = []
        for rid in (50, 51, 52):
            self.lost(rid)
            said += self.run_pass(self.snap(rid))
        self.assertEqual(len(self.rerunner.started), 3)
        self.assertIn("lost its runner: rerun (nothing was tested)", said[0])
        self.assertEqual(len(self.inbox.lines), 1)
        self.assertIn("RUNNER LOST", self.inbox.lines[0])
        self.assertIn("ci-runner-check-2", self.inbox.lines[0])
        self.assertIn(JOB, self.inbox.lines[0])

    # the capacity cases of PassTest, run again over a lost-runner signature, mean nothing here
    test_a_capacity_lost_run_has_only_its_lost_job_rerun_once_however_often_it_is_read = None
    test_three_lost_runs_in_a_row_say_it_to_the_owner_once_and_a_run_that_ran_ends_the_streak = None
    test_a_refused_rerun_is_said_and_a_real_failure_is_left_to_the_red_path = None

    def test_the_two_streaks_are_counted_apart(self):
        for rid, sig in ((50, "capacity"), (51, "runner-lost"), (52, "capacity")):
            A.save_run_sigs(O_R, {"databaseId": rid, "number": rid, "headSha": "a" * 40}, WF, [(JOB, sig, NO_RUNNER)])
            self.run_pass(self.snap(rid))
        self.assertEqual(self.inbox.lines, [], "a run of the other kind ends a streak")


class OlderRunPassTest(PassTest):
    """Code reports 52637982434 (2026-12-31): a full run's rows take two days, and one-row dispatches created after it end
    first, so the full run ending with `mutation (http)`'s runner lost was never its workflow's newest decided run. A red run
    on main updated within LOST_RECENT_SECONDS is read for lost jobs too, whatever came after it."""

    def older(self, rid, at):
        return {"databaseId": rid, "number": rid, "status": "completed", "conclusion": "failure", "updatedAt": at,
                "headSha": "a" * 40, "workflowName": WF}

    def run_pass(self, snap, failed=()):
        return A.capacity_pass(O_R, snap, runs=FakeRuns(failed), rerunner=self.rerunner, inbox=self.inbox,
                               now=A.iso_epoch("2026-12-31T12:00:00Z"))

    def test_a_lost_run_older_than_its_workflows_newest_decided_one_is_rerun_once(self):
        A.save_run_sigs(O_R, {"databaseId": 637, "number": 637, "headSha": "a" * 40}, WF, [(JOB, "runner-lost", LOST)])
        green_newer = {"gate": [], "outside": []}  # the workflow's newest decided run passed: no outside row
        said = self.run_pass(green_newer, [self.older(637, "2026-12-31T11:00:00Z")])
        self.assertEqual(self.rerunner.started, [(O_R, 937)])
        self.assertIn("lost its runner: rerun (nothing was tested)", said[0])
        self.run_pass(green_newer, [self.older(637, "2026-12-31T11:00:00Z")])
        self.assertEqual(len(self.rerunner.started), 1)

    def test_a_lost_run_past_the_recent_window_is_left_alone(self):
        A.save_run_sigs(O_R, {"databaseId": 638, "number": 638, "headSha": "a" * 40}, WF, [(JOB, "runner-lost", LOST)])
        self.run_pass({"gate": [], "outside": []}, [self.older(638, "2026-12-30T12:00:00Z")])
        self.assertEqual(self.rerunner.started, [])

    test_a_capacity_lost_run_has_only_its_lost_job_rerun_once_however_often_it_is_read = None
    test_three_lost_runs_in_a_row_say_it_to_the_owner_once_and_a_run_that_ran_ends_the_streak = None
    test_the_same_run_lost_again_after_its_rerun_is_rerun_again_then_told_when_its_reruns_are_spent = None
    test_a_refused_rerun_is_said_and_a_real_failure_is_left_to_the_red_path = None


class TickScenarioTest(RedsBase):
    """The whole tick: main's newest run ended with a macOS job no runner took (Tool self-tests #775's shape) -- no red
    opens for it and its job is rerun, run after run."""

    def test_the_tick_opens_no_red_and_reruns_each_lost_job(self):
        rerunner, ctx = FakeRerunner(), case_context()
        for n, rid in enumerate((70, 71, 72)):
            self.put("runs.json", [run(rid, 700 + n, "Main", "main.yml", self.sha, conclusion="failure")])
            self.put(f"run-{rid}.json", {"jobs": [{"name": JOB, "status": "completed", "conclusion": "cancelled",
                                                   "databaseId": 900 + n, "steps": []}], "headSha": self.sha, "url": "u",
                                         "number": 700 + n, "status": "completed", "conclusion": "failure",
                                         "workflowName": "Main"})
            self.put(f"api-repos_pawelkrupinski_movies_check-runs_{900 + n}_annotations.json",
                     [{"annotation_level": "failure", "message": NO_RUNNER}])
            A.red_tick(self.st, A.SHORT["movies"], self.r.path, self.snap(), now_=self.t[0], dispatch=False, rerunner=rerunner,
                       registry=registry(A), blocker=ctx.caches.status.blocker, clock=ctx.clock, inbox=ctx.inbox,
                       lander_landed_at=ctx.caches.lander_landed_at, link_reads=ctx.caches.link_reads,
                       main_fetched=ctx.caches.main_fetched, missing_row_said=ctx.caches.missing_row_said,
                       never_green_at=ctx.caches.never_green_at, retired=ctx.caches.retired, runs=ctx.runs,
                       trailer_fixes=ctx.caches.trailer_fixes, sleeps=case_context().sleeps, looks=case_context().caches.main_looks)
            self.assertEqual([it for it in self.st.items("red") if not A.is_terminal("red", it["state"])], [], rid)
        self.assertEqual(rerunner.started, [(A.SHORT["movies"] and O_R, 900 + n) for n in range(3)])


if __name__ == "__main__":
    unittest.main()
