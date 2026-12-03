"""A check that failed for INFRA reasons is retried AT ONCE (no backoff), counted against the runner, never the change
(the owner, 2026-12-04: `queued: check-failed-infra` held 20 changes, p50 5.8 min, p90 29.5 min, before their retry).
Tightened so a real failure is never retried as infra: only the high-confidence kinds, never beside a failing test, at
most FAST_RETRY_CAP times per change per check (then the failure is judged as it is), and a runner whose checks fail
infra-wise twice in a row opens a condition."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from fake_clock import FakeClock  # noqa: E402

LOST = ("RUNNER LOST: The self-hosted runner lost communication with the server (job check (rest), runner "
        "ci-runner-movies-3)")
CHECK = "-- check (rest)"
TEST_RED = "[info] *** FAILED ***\n[error] Failed: Total 3, Failed 1"


def fresh(name="e1"):
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "entries"))
    st = A.Store(path=os.path.join(d, "store.db"), clock=A.wall_epoch)
    e = {"id": name, "seq": 1, "status": "checking", "worktree": "/w"}
    A.write_json(os.path.join(d, "entries", f"{name}.json"), e)
    return d, st, e


class FastInfraRetryTest(unittest.TestCase):
    def setUp(self):
        self.saved, A.wlog = A.wlog, lambda d_, m: None
        self.clock, self.inbox = FakeClock(), case_context().inbox

    def tearDown(self):
        A.wlog = self.saved

    def fail(self, st, d, e, out):
        return A.requeued_for_laptop_failure(st, "/r", d, e, out, "on ci-runner", self.clock, inbox=self.inbox)

    def test_a_runner_lost_check_is_due_at_once_not_after_the_backoff(self):
        d, st, e = fresh()
        self.assertTrue(self.fail(st, d, e, f"{CHECK}\n{LOST}"))
        self.assertEqual(e["status"], "queued")
        self.assertEqual(e["retry_after"], self.clock.time())  # due now: the infra backoff is 300 s
        self.assertEqual(st.item("change", "e1")["data"].get("infra_attempts"), 1)

    def test_the_retry_names_the_runner_to_avoid_and_a_second_failure_adds_the_next(self):
        d, st, e = fresh()
        self.fail(st, d, e, f"{CHECK}\n{LOST}")
        self.assertEqual(e["avoid_runners"], ["ci-runner-movies-3"])
        e["status"] = "checking"
        self.fail(st, d, e, f"{CHECK}\n{LOST.replace('movies-3', 'movies-5')}")
        self.assertEqual(e["avoid_runners"], ["ci-runner-movies-3", "ci-runner-movies-5"])

    def test_the_cap_is_two_a_check_then_the_failure_is_judged_as_a_red_and_said_so(self):
        d, st, e = fresh()
        for n in (1, 2):
            self.assertTrue(self.fail(st, d, e, f"{CHECK}\n{LOST}"), n)
            e["status"] = "checking"
        self.assertFalse(self.fail(st, d, e, f"{CHECK}\n{LOST}"))  # not requeued: the caller judges it
        self.assertEqual(e["status"], "checking")
        self.assertIn("check (rest)", e["infra_exhausted"])
        self.assertIn("2 infra retries", e["infra_exhausted"])

    def test_the_cap_counts_each_check_on_its_own(self):
        d, st, e = fresh()
        for _ in (1, 2):
            self.fail(st, d, e, f"{CHECK}\n{LOST}")
            e["status"] = "checking"
        self.assertTrue(self.fail(st, d, e, f"-- check (heavy)\n{LOST}"))

    def test_no_retry_when_a_test_failed_beside_an_infra_signature(self):
        d, st, e = fresh()
        for out in (f"{CHECK}\n{LOST}\n{TEST_RED}",
                    f"{CHECK}\nfailed to connect to server\n{TEST_RED}"):
            self.assertFalse(self.fail(st, d, e, out), out)
            self.assertEqual(e["status"], "checking")

    def test_no_retry_on_a_plain_test_failure(self):
        d, st, e = fresh()
        self.assertFalse(self.fail(st, d, e, f"{CHECK}\n{TEST_RED}"))

    def test_the_time_cap_keeps_its_own_backoff_retry(self):
        d, st, e = fresh()
        out = f"{CHECK}\nchecks ran past 80 minutes and were stopped"
        self.assertTrue(self.fail(st, d, e, out))
        self.assertGreater(e["retry_after"], self.clock.time() + 200)  # not high-confidence infra: no fast path
        self.assertNotIn("avoid_runners", e)


class RunnerConditionTest(unittest.TestCase):
    def setUp(self):
        self.saved, A.wlog = A.wlog, lambda d_, m: None
        self.clock, self.inbox = FakeClock(), case_context().inbox

    def tearDown(self):
        A.wlog = self.saved

    def strike(self, st, d, e, runner="3"):
        e["status"] = "checking"
        A.requeued_for_laptop_failure(st, "/r", d, e, f"{CHECK}\n{LOST.replace('movies-3', 'movies-' + runner)}",
                                      "on ci-runner", self.clock, inbox=self.inbox)

    def conditions(self, st):
        return [c["key"] for c in A.open_conditions(st)]

    def test_two_infra_failures_in_a_row_open_a_runner_condition(self):
        d, st, e = fresh()
        self.strike(st, d, e)
        self.assertEqual(self.conditions(st), [])
        self.strike(st, d, e)
        self.assertEqual(self.conditions(st), ["runner-infra-ci-runner-movies-3"])

    def test_two_different_runners_open_none(self):
        d, st, e = fresh()
        self.strike(st, d, e, "3")
        self.strike(st, d, e, "5")
        self.assertEqual(self.conditions(st), [])

    def test_the_condition_clears_once_the_runner_is_quiet_again(self):
        d, st, e = fresh()
        self.strike(st, d, e)
        self.strike(st, d, e)
        quiet = A.RUNNER_STREAK_WINDOW + 1
        probe = A.probe_runner_infra({"runner": "ci-runner-movies-3"}, st=st, now=lambda: A.epoch_now() + quiet)
        self.assertTrue(probe[0])


if __name__ == "__main__":
    unittest.main()
