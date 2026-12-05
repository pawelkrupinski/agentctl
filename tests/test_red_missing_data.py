"""A RED THAT LACKED DATA IS ANSWERED BY A FRESH RECORDING (the owner, 2026-12-05, on decision bf6a6cd2728f: "just kick
off the recording whenever we're missing data, make it automatic if possible"). Verify scrape recording #71 on re-verified
the one recording 47441897331, which lacked TMDB/IMDb answers, and failed the same way each time: a replay of missing
data proves nothing. lib/agentctl/redmissingdata.py; the rule is the row of .github/red-workflows.tsv."""
import calendar, json, os, sys, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from test_reds import RedsBase  # noqa: E402
from test_red import run  # noqa: E402

RULES = ("workflow\tverify_dispatch\treplay\twhy\ton_missing_data\n"
         "Verify scrape recording\tyes\t-\tthe owner 2026-12-05: a fresh recording, not a replay\tRecord scrape fixtures\n")
VERIFY = "name: Verify scrape recording\non:\n  workflow_dispatch:\n"
RECORD = "name: Record scrape fixtures\non:\n  schedule:\n    - cron: '31 23 * * *'\n  workflow_dispatch:\n"
LACKING = "convergence (uk)\tReplay\t2026-12-05T08:00:00Z HERMETIC: no recorded fixture tmdb/search for GET http://x -- live fill refused\n"
COMPLETE = "convergence (uk)\tReplay\t2026-12-05T08:00:00Z [info] - GermanyConvergenceSpec should serve Bambi *** FAILED ***\n"
RECORD_DISPATCHES = "actions/workflows/record-scrape-fixtures.yml/dispatches"


class MissingDataTest(RedsBase):
    def red_verify(self, log, extra_runs=(), sent_ago=None):
        self.put("runs.json", [run(40, 20, "Main", "main.yml", self.sha),
                               run(39, 19, "Identity model convergence", "identity-model-convergence.yml", self.sha),
                               run(70, 71, "Verify scrape recording", "verify-scrape-recording.yml", self.sha, conclusion="failure"),
                               *extra_runs])
        self.put("run-70.json", {"jobs": [{"name": "convergence (uk)", "status": "completed", "conclusion": "failure",
                                           "steps": [{"name": "Replay", "conclusion": "failure"}]}], "headSha": self.sha,
                                 "url": "u", "number": 71, "status": "completed", "conclusion": "failure",
                                 "workflowName": "Verify scrape recording"})
        self.put("run-70.log", log)
        self.r.write(A.RED_WORKFLOWS_FILE, RULES)
        self.r.write(".github/workflows/verify-scrape-recording.yml", VERIFY)
        self.r.write(".github/workflows/record-scrape-fixtures.yml", RECORD)
        self.r.commit("the workflows")
        self.r.push()
        self.posted = []
        saved = (A.api, A.record_dispatch)

        def api(o_r, method, path, params=None, body=None):  # the dispatches are recorded, every read answers as before
            return self.posted.append((path, body)) if method == "POST" else saved[0](o_r, method, path, params=params, body=body)
        A.api = api
        A.record_dispatch = lambda **kw: None
        self.addCleanup(lambda: (setattr(A, "api", saved[0]), setattr(A, "record_dispatch", saved[1])))
        if sent_ago is not None:
            self.st.meta_set("missing-data-record:Record scrape fixtures", self.t[0] - sent_ago)
        self.tick()

    def test_a_red_whose_replay_missed_recorded_answers_dispatches_one_new_recording(self):
        self.red_verify(LACKING)
        self.assertEqual([p for p, _ in self.posted], [RECORD_DISPATCHES])
        self.assertIn(self.posted[0][1]["inputs"]["pin-hermetic"], ("true", "false"))
        it = self.only()
        self.assertEqual(it["state"], "fix-pending")
        self.assertIn("a new recording, not a replay", it["data"]["fix"]["verify"])
        self.tick(advance=60)
        self.assertEqual(len(self.posted), 1)  # parked: the next tick sends nothing

    def test_a_red_that_is_a_real_test_failure_on_complete_data_dispatches_no_recording(self):
        self.red_verify(COMPLETE)
        self.assertEqual(self.posted, [])
        self.assertEqual(self.only()["state"], "offered")  # an ordinary red: a fixer's

    def test_a_missing_data_red_inside_the_debounce_waits_for_the_recording_already_sent(self):
        self.red_verify(LACKING, sent_ago=3600)
        self.assertEqual(self.posted, [])
        it = self.only()
        self.assertEqual(it["state"], "fix-pending")
        self.assertIn("at most one per 6 h", it["data"]["fix"]["verify"])

    def test_a_missing_data_red_past_the_debounce_dispatches_again(self):
        self.red_verify(LACKING, sent_ago=7 * 3600)
        self.assertEqual([p for p, _ in self.posted], [RECORD_DISPATCHES])

    def test_a_missing_data_red_with_a_recording_in_flight_dispatches_none(self):
        self.red_verify(LACKING, extra_runs=[run(80, 236, "Record scrape fixtures", "record-scrape-fixtures.yml", "0" * 40,
                                                 status="in_progress")])
        self.assertEqual(self.posted, [])
        it = next(i for i in self.st.items("red") if i["data"]["workflow"] == "Verify scrape recording")
        self.assertEqual(it["state"], "fix-pending")
        self.assertIn("already running", it["data"]["fix"]["verify"])

    def test_the_pin_follows_the_recording_workflows_weekly_window(self):
        at = lambda s: float(calendar.timegm(time.strptime(s, "%Y-%m-%d %H")))
        for stamp, pinned in (("2026-12-06 11", False), ("2026-12-06 12", True), ("2026-12-07 11", True),
                              ("2026-12-07 12", False), ("2026-12-03 03", False)):
            self.assertEqual(A.pin_window(at(stamp)), pinned, stamp)

    def test_the_policy_row_reads_the_workflow_to_dispatch(self):
        self.r.write(A.RED_WORKFLOWS_FILE, RULES + "Nightly stress\tno\t-\twhy\n")
        self.r.commit("rules")
        self.assertEqual(A.red_workflow_policy(self.r.path, "Verify scrape recording", "HEAD")["on_missing_data"],
                         "Record scrape fixtures")
        self.assertIsNone(A.red_workflow_policy(self.r.path, "Nightly stress", "HEAD")["on_missing_data"])


if __name__ == "__main__":
    unittest.main()
