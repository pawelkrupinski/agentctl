"""Repros of open red re-offer / re-dispatch issues (classification, 2026-11-19)."""
import json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A, put_change  # noqa: E402
from harness import case_context  # noqa: E402
from test_red import run  # noqa: E402
from test_reds import ReOfferBase  # noqa: E402
from test_agentctl import sh  # noqa: E402
from test_red import RedBase  # noqa: E402
from test_red_repos import RedReposBase, CORE  # noqa: E402


class ReOfferLoopTest(ReOfferBase):
    def test_20261107T224109_5c81e4_an_untrailered_fix_on_main_with_its_proving_run_queued_holds_the_red(self):
        self.tick()
        _wt, sha = self.land("fix FooSpec, no trailer")  # landed by another agent; no Fixes-Red, no fixer verdict
        self.queue_run(sha, "queued")
        for _ in range(3):
            self.tick(advance=120)
        it = self.only()
        self.assertEqual(it["state"], "fix-pending", it["data"].get("history")[-1:])

    def test_20261207_a_run_on_the_way_that_still_fails_re_offers_the_red_even_with_another_run_on_the_way(self):
        """Identity takes #750/#752 (2026-12-07): the red awaited a run that failed the same way, was offered again, and
        at once parked on the NEXT queued run holding another untrailered commit -- ~7 h of fix-pending, nobody fixing."""
        self.tick()
        _wt, sha = self.land("fix FooSpec, no trailer")
        self.queue_run(sha, "queued")
        self.tick(advance=120)
        self.assertEqual(self.only()["state"], "fix-pending")
        self.t[0] += 300
        # the awaited run (id 50, #23) is decided and fails the very same way; another commit lands and its run queues
        self.main_red(50, 23)
        self.put("run-50.json", {**json.load(open(os.path.join(self.d, "run-50.json"))), "headSha": sha})
        _wt2, sha2 = self.land("fix BarSpec, no trailer", name="repo-wt-fix2")
        self.put("runs.json", [run(51, 24, "Main", "main.yml", sha2, status="queued", created=A.iso_at(self.t[0]))]
                 + [dict(r, headSha=sha, createdAt=A.iso_at(self.t[0]), updatedAt=A.iso_at(self.t[0])) if r["databaseId"] == 50 else r
                    for r in json.load(open(os.path.join(self.d, "runs.json")))])
        for _ in range(3):
            self.tick(advance=120)
        it = self.only()
        self.assertNotEqual(it["state"], "fix-pending", (it["data"].get("fix"), it["data"].get("history")[-2:]))

    def test_red_dispatch_says_why_a_fix_pending_red_is_not_dispatched(self):
        from agentctl.reddispatchcmd import not_dispatched_why
        d = {"key": "k", "workflow": "Main", "jobs": ["j"], "fix": {"verify": "awaiting #24, which contains abc"}}
        line = not_dispatched_why({"state": "fix-pending", "data": d}, None)
        self.assertIn("fix-pending (awaiting #24, which contains abc)", line)
        self.assertIn("offered again when", line)
        self.assertIn("is offered (taker wanted)", not_dispatched_why({"state": "offered", "data": {**d, "fix": None}}, {"reason": "taker wanted"}))

    BACKTEST_WF = ("name: Alert backtest\non:\n  schedule:\n    - cron: '0 13 * * *'\n  workflow_dispatch:\njobs:\n"
                   "  backtest:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v5\n"
                   "      - name: Backtest\n        run: scripts/backtest-alerts\n      - name: Publish\n"
                   "        run: scripts/ci/gh-release.sh upload\n")
    TELEMETRY = "      - uses: ./.github/actions/job-telemetry\n        with:\n          phase: {}\n"

    def alert_backtest_red(self, holder=True):
        """Alert backtest #21 red on main (an outside red), failing in its step `Backtest`; leased to its fixer when
        holder: (the red, the holder's worktree or None)."""
        self.r.write(".github/workflows/alert-backtest.yml", self.BACKTEST_WF)
        self.r.write(".github/workflows/scrape.yml", "name: Scrape\non: push\njobs:\n  scrape:\n    steps:\n"
                     "      - uses: actions/checkout@v5\n      - run: scripts/ci/gh-release.sh upload\n")
        self.r.write("scripts/backtest-alerts", "#!/bin/sh\nbacktest\n")
        self.r.write("scripts/ci/gh-release.sh", "#!/bin/sh\nrelease\n")
        self.r.commit("the backtest workflow")
        self.r.push()
        self.put("runs.json", [run(40, 20, "Main", "main.yml", self.sha), run(39, 19, "Identity model convergence",
                                                                             "identity-model-convergence.yml", self.sha),
                               run(70, 21, "Alert backtest", "alert-backtest.yml", self.sha, conclusion="failure")])
        self.put("run-70.json", {"jobs": [{"name": "backtest", "status": "completed", "conclusion": "failure",
                                           "steps": [{"name": "Backtest", "conclusion": "failure"}]}], "headSha": self.sha,
                                 "url": "u", "number": 21, "status": "completed", "conclusion": "failure",
                                 "workflowName": "Alert backtest"})
        self.put("run-70.log", "backtest\tBacktest\t2026-11-22T13:00:00Z   MongodInternalAssertionsRising  quiet  0.00%\n")
        self.tick()
        it = self.only()
        wt = None
        if holder:
            wt = self.r.worktree("repo-wt-owner", branch="repo-wt-owner")
            self.st.acquire(A.red_lease(it["data"]["key"]), "laptop:claim:owner@" + wt, 1800, 3600,
                            meta={"kind": "claim", "worktree": wt})
            self.tick(advance=5)
            self.assertEqual(self.only()["state"], "leased")
        return self.only(), wt

    def test_20261122_alert_backtest_21_a_change_adding_telemetry_steps_to_every_workflow_is_no_fix(self):
        """Alert backtest #21 (5254bffda9d2.4): ci-cpu (no Fixes-Red) added the job-telemetry steps to every job of
        every workflow, alert-backtest.yml among them, and was taken for the red's fix: its owner's lease revoked, the
        red parked fix-pending on a change that never touched what fails. Editing the workflow FILE links nothing."""
        it, wt = self.alert_backtest_red()
        telemetry = self.BACKTEST_WF.replace("      - uses: actions/checkout@v5\n", "      - uses: actions/checkout@v5\n"
                                             "      # the job's measurements\n" + self.TELEMETRY.format("start")) \
            + self.TELEMETRY.format("finish")
        e = self.queued_entry("the telemetry action, no trailer", "waiting", path=".github/actions/job-telemetry/action.yml")
        cwt = e["worktree"]
        self.r.write(".github/workflows/alert-backtest.yml", telemetry, at=cwt)
        self.r.write(".github/workflows/scrape.yml", "name: Scrape\non: push\njobs:\n  scrape:\n    steps:\n"
                     + self.TELEMETRY.format("start"), at=cwt)
        sha = self.r.commit("job telemetry in every job, no trailer", at=cwt)
        d = A.waiting_state(self.r.path)[0]
        e.update(head=sha, commits=[e["commits"][0], sha])
        put_change(A.CurrentStore(A.process_store, A.epoch_now), d, e)
        for _ in range(2):
            self.tick(advance=120)
        it = self.only()
        self.assertEqual(it["state"], "leased", f"its fixer goes on: {it['data'].get('history', [])[-1:]}")
        self.assertIsNone(it["data"].get("fix"))
        self.assertFalse(os.path.exists(os.path.join(wt, "RED-STOP.md")), "the fixer is never stopped for it")
        self.assertIsNone(A.red_change_link(self.r.path, it["data"], e["commits"], runs=case_context().runs, link_reads=case_context().caches.link_reads))

    def test_a_change_to_the_failing_step_links_an_outside_red_and_never_stops_its_fixer(self):
        """The same red: a change editing its failing step itself (no trailer) may well be its fix -- linked, and its
        live fixer is told, never stopped: the red stays leased."""
        it, wt = self.alert_backtest_red()
        e = self.queued_entry("backtest: judge young alerts, no trailer", "waiting", path="notes.txt")
        d = A.waiting_state(self.r.path)[0]
        cwt = e["worktree"]
        self.r.write(".github/workflows/alert-backtest.yml",
                     self.BACKTEST_WF.replace("run: scripts/backtest-alerts", "run: scripts/backtest-alerts --young 7"),
                     at=cwt)
        sha = self.r.commit("backtest: judge young alerts, no trailer", at=cwt)
        e.update(head=sha, commits=[sha])
        put_change(A.CurrentStore(A.process_store, A.epoch_now), d, e)
        self.tick(advance=120)
        it = self.only()
        self.assertEqual(it["state"], "leased", it["data"].get("history", [])[-1:])
        self.assertEqual(A.red_change_link(self.r.path, it["data"], [sha], runs=case_context().runs, link_reads=case_context().caches.link_reads), A.LINK_STEP)
        self.assertEqual(it["data"].get("linked_told"), e["id"])
        with open(os.path.join(wt, "RED-NOTE.md")) as f:
            self.assertIn(f"{e['id']} (no Fixes-Red) changes its failing step", f.read())
        self.assertFalse(os.path.exists(os.path.join(wt, "RED-STOP.md")))

    def test_a_script_only_the_failing_step_runs_is_its_code_a_shared_one_is_not(self):
        it, _wt = self.alert_backtest_red(holder=False)
        main = sh(self.r.path, "git", "rev-parse", "HEAD")
        self.assertEqual(A.red_link_reads(self.r.path, main, it["data"], runs=case_context().runs, link_reads=case_context().caches.link_reads)[2], {"scripts/backtest-alerts"},
                         "gh-release.sh is run by the Publish step and by Scrape: shared tooling, no link")
        wt = self.r.worktree("repo-wt-code", branch="repo-wt-code")
        self.r.write("scripts/backtest-alerts", "#!/bin/sh\nbacktest --young\n", at=wt)
        own = self.r.commit("the backtest's young verdict, no trailer", at=wt)
        self.r.write("scripts/ci/gh-release.sh", "#!/bin/sh\nrelease --retry\n", at=wt)
        shared = self.r.commit("release retries, no trailer", at=wt)
        self.assertEqual(A.red_change_link(self.r.path, it["data"], [own], runs=case_context().runs, link_reads=case_context().caches.link_reads), A.LINK_CODE)
        self.assertIsNone(A.red_change_link(self.r.path, it["data"], [shared], runs=case_context().runs, link_reads=case_context().caches.link_reads))

    def test_20261112T164528_14afee_a_reds_own_run_rerun_green_clears_it_never_re_offers_it(self):
        self.tick()
        self.assertEqual(self.only()["state"], "offered")
        # GitHub's rerun of run 40 (#20): same databaseId and number, attempt 2 concluded success
        runs = json.load(open(os.path.join(self.d, "runs.json")))
        self.put("runs.json", [{**r, "conclusion": "success"} if r["databaseId"] == 40 else r for r in runs])
        self.tick(advance=120)
        live = [i for i in self.st.items("red") if not A.is_terminal("red", i["state"])]
        self.assertEqual([i["data"].get("red_kind") for i in live], ["flake"],
                         "the failing run's own rerun is green: the red is over, not offered again -- and, no commit "
                         "between, a flake of its own (never rerun to green)")

    def flake_with_its_fix_landed(self):
        """The red #20 is a flake (its own run rerun green), its fix landed and the red in fix-pending: (its id, the fix)."""
        self.tick()
        runs = json.load(open(os.path.join(self.d, "runs.json")))
        self.put("runs.json", [{**r, "conclusion": "success"} if r["databaseId"] == 40 else r for r in runs])
        self.tick(advance=120)
        flake = next(i for i in self.st.items("red") if i["data"].get("red_kind") == "flake")
        _wt, sha = self.land("make FooSpec deterministic\n\nFixes-Red: 20")
        for _ in range(2):
            self.tick(advance=60)
        self.assertEqual(self.st.item("red", flake["id"])["state"], "fix-pending")
        return flake["id"], sha

    def decided_run(self, sha, conclusion="success"):
        self.put("runs.json", [run(50, 23, "Main", "main.yml", sha, conclusion=conclusion, created=A.iso_at(self.t[0]))]
                 + json.load(open(os.path.join(self.d, "runs.json"))))

    def test_20261210_a_flakes_landed_fix_is_proven_by_a_green_run_holding_it(self):
        """Tool self-tests #876 (f09d3bdbefad.2): its fix 494dabc707 landed on 2026-12-06 and #881, on that very commit,
        was green; a flake reads `not gone` for ever, so no run proved it, it was set aside and 2900 fixers were started."""
        flake, sha = self.flake_with_its_fix_landed()
        self.decided_run(sha)
        self.tick(advance=120)
        self.assertEqual(self.st.item("red", flake)["state"], "verified")

    def test_a_green_run_without_the_fix_proves_no_flake_fixed(self):
        flake, _sha = self.flake_with_its_fix_landed()
        self.decided_run(self.sha)
        self.tick(advance=120)
        self.assertEqual(self.st.item("red", flake)["state"], "fix-pending")

    def test_a_flakes_fix_set_aside_unverified_is_proven_by_a_later_green_run_holding_it(self):
        flake, sha = self.flake_with_its_fix_landed()
        A.red_fix_unverifiable(self.st, self.st.item("red", flake), "unverified for 6 h", self.t[0])
        it = self.st.item("red", flake)
        self.assertEqual((it["state"], it["data"]["unverified"]), ("offered", [sha]))
        self.decided_run(sha)
        self.tick(advance=120)
        self.assertEqual(self.st.item("red", flake)["state"], "verified")

    def test_a_refuted_fix_of_a_flake_proves_nothing(self):
        from agentctl.redhistory import red_flake_evidence
        _flake, sha = self.flake_with_its_fix_landed()
        snap = {"latest": {"Main": {"conclusion": "success", "headSha": sha, "number": 23}}}
        d = {"red_kind": "flake", "key": "k", "workflow": "Main", "unverified": [sha]}
        self.assertIn(sha[:10], red_flake_evidence(d, {}, snap, self.r.path))
        self.assertIsNone(red_flake_evidence({**d, "refuted": [sha]}, {}, snap, self.r.path))
        self.assertIsNone(red_flake_evidence(d, {"k": {}}, snap, self.r.path), "it fails this way now")

    CAPTURE_WF = ("name: Identity capture\non:\n  schedule:\n    - cron: '0 3 * * 1'\n  workflow_dispatch:\njobs:\n"
                  "  capture:\n    steps:\n      - name: Run\n        run: scripts/ci/capture.sh\n")

    def test_20261106T102105_327f4c_a_queued_change_editing_the_red_workflows_failing_step_holds_the_red(self):
        """family-shards fixed exactly the explorer's shard timeouts in its failing step, with no trailer: an offered
        red waits for it (fix-pending) rather than sending a fixer whose fix would conflict with it."""
        self.r.write("scripts/ci/capture.sh", "#!/bin/sh\ncapture\n")
        self.r.commit("the capture script")
        self.r.push()
        self.outside_capture_red()
        self.r.write(".github/workflows/identity-capture.yml", self.CAPTURE_WF)
        self.r.commit("the workflow runs the script")
        self.r.push()
        self.tick(advance=60)
        e = self.queued_entry("shard the capture workflow, no trailer", "waiting", path="shards.txt")
        self.r.write(".github/workflows/identity-capture.yml",
                     self.CAPTURE_WF.replace("        run:", "        timeout-minutes: 90\n        run:"), at=e["worktree"])
        sha = self.r.commit("shard the capture workflow, no trailer", at=e["worktree"])
        e.update(head=sha, commits=e["commits"] + [sha])
        put_change(A.CurrentStore(A.process_store, A.epoch_now), A.waiting_state(self.r.path)[0], e)
        self.assertFalse(e.get("fixes"))
        for status in ("waiting", "checking"):
            d = A.waiting_state(self.r.path)[0]
            e["status"] = status
            put_change(A.CurrentStore(A.process_store, A.epoch_now), d, e)
            self.tick(advance=120)
            it = self.only()
            self.assertEqual(it["state"], "fix-pending",
                             f"{status}: a queued change editing the red's own workflow file is its fix on the way, not "
                             f"a reason to send another fixer ({it['data'].get('history')[-1:]})")

    def test_a_queued_untrailered_change_editing_a_script_the_gate_reds_job_runs_is_no_fix(self):
        """2026-11-20, Main #2716: metrics-packages (no Fixes-Red) edited scripts/ci/coupling_ratchet.py, which Main's
        failing job reads, and was taken as the gate red's fix on its way -- "landing on red (Fixes-Red), queued" -- so
        the red's real fixer was stopped. A gate red's fix carries `Fixes-Red:` (nothing else lands while it is red):
        an untrailered change waiting on that very gate is never its fix."""
        self.r.write(".github/workflows/main.yml", "name: Main\non: push\njobs:\n  test:\n    name: test (rest)\n"
                     "    steps:\n      - name: Run tests\n        run: scripts/ci/run-tests.sh\n")
        self.r.write("scripts/ci/run-tests.sh", "#!/bin/sh\nsbt test\n")
        self.r.commit("the workflow")
        self.r.push()
        self.tick()
        e = self.queued_entry("tidy the test runner, no trailer", "queued", path="scripts/ci/run-tests.sh")
        self.assertFalse(e.get("fixes"))
        reads = A.red_job_reads(self.r.path, sh(self.r.path, "git", "rev-parse", "HEAD"), self.only()["data"], runs=case_context().runs)
        self.assertIn("scripts/ci/run-tests.sh", reads["files"], "the change does edit a file the failing job reads")
        for _ in range(2):
            self.tick(advance=120)
        it = self.only()
        self.assertNotEqual(it["state"], "fix-pending", f"{it['data'].get('fix')}")
        self.assertIsNone(it["data"].get("fix"))

    def test_a_fixer_lapsing_with_its_fixes_red_commit_unlanded_is_offered_again_to_land_it_despite_an_untrailered_change(self):
        """Main #2716: its owner's lease lapsed with 256d2571c (`Fixes-Red: 2716`) committed and unlanded, while the
        red read "fix ... landing on red" for an untrailered change -- nobody chased the real fix. The red goes back to a
        fixer, briefed with the commits left in that worktree, never parked on a change that is no fix."""
        self.r.write(".github/workflows/main.yml", "name: Main\non: push\njobs:\n  test:\n    name: test (rest)\n"
                     "    steps:\n      - name: Run tests\n        run: scripts/ci/run-tests.sh\n")
        self.r.write("scripts/ci/run-tests.sh", "#!/bin/sh\nsbt test\n")
        self.r.commit("the workflow")
        self.r.push()
        self.tick()
        key = self.only()["data"]["key"]
        wt = self.r.worktree("repo-wt-fixer", branch="repo-wt-fixer")
        self.st.acquire(A.red_lease(key), "laptop:claim:fixer@" + wt, 1800, 3600, meta={"kind": "claim", "worktree": wt})
        self.tick(advance=5)
        self.assertEqual(self.only()["state"], "leased")
        self.r.write("FooSpec.scala", "fixed\n", at=wt)
        fix = self.r.commit("FooSpec: the fix\n\nFixes-Red: 20", at=wt)
        self.queued_entry("tidy the test runner, no trailer", "queued", path="scripts/ci/run-tests.sh")
        self.tick(advance=60)
        self.assertEqual(self.only()["state"], "leased", "an untrailered change never stops the red's fixer")
        self.tick(advance=3700)  # the lease lapses (past its max hold) with the fix committed, unlanded
        it = self.only()
        self.assertEqual(it["state"], "offered", it["data"].get("history", [])[-1:])
        self.assertEqual(it["data"]["prior_work"]["commits"], [fix[:10]], "the next fixer is pointed at the fix")

    def test_a_queued_untrailered_change_editing_only_a_script_an_outside_reds_workflow_runs_is_no_fix(self):
        """The same red (Order independence #89) took metrics-packages for its fix through
        scripts/ci/coupling_ratchet.py, a script many jobs read. Without a trailer, a script links a change to it only
        when no other job runs it (redfixcheck.py): here another workflow's job runs it too."""
        self.r.write("scripts/ci/capture.sh", "#!/bin/sh\ncapture\n")
        self.r.write(".github/workflows/nightly.yml", "name: Nightly\non: push\njobs:\n  n:\n    steps:\n"
                     "      - run: scripts/ci/capture.sh --dry-run\n")
        self.r.commit("the capture script")
        self.r.push()
        self.outside_capture_red()
        self.r.write(".github/workflows/identity-capture.yml",
                     "name: Identity capture\non:\n  schedule:\n    - cron: '0 3 * * 1'\n  workflow_dispatch:\n"
                     "jobs:\n  capture:\n    steps:\n      - name: Run\n        run: scripts/ci/capture.sh\n")
        self.r.commit("the workflow runs the script")
        self.r.push()
        self.tick(advance=60)
        self.queued_entry("tidy the capture script, no trailer", "waiting", path="scripts/ci/capture.sh")
        for _ in range(2):
            self.tick(advance=120)
        it = self.only()
        self.assertNotEqual(it["state"], "fix-pending", f"{it['data'].get('fix')}")

    def test_a_red_parked_on_an_untrailered_change_that_no_longer_links_it_goes_back_to_its_holder(self):
        """Order independence #89 sat fix-pending on metrics-packages (linked through a script before that link was
        dropped) while its family owner still held the lease: ci-why kept naming that change as its fix. A pending fix
        whose change no longer links the red is no fix: the red is its live holder's again (offered with none)."""
        self.r.write("scripts/ci/capture.sh", "#!/bin/sh\ncapture\n")
        self.r.commit("the capture script")
        self.r.push()
        it = self.outside_capture_red()
        wt = self.r.worktree("repo-wt-owner", branch="repo-wt-owner")
        self.st.acquire(A.red_lease(it["data"]["key"]), "laptop:claim:owner@" + wt, 1800, 3600,
                        meta={"kind": "claim", "worktree": wt})
        e = self.queued_entry("tidy the capture script, no trailer", "waiting", path="scripts/ci/capture.sh")
        self.st.put_item("change", e["id"], "waiting", {"worktree": e["worktree"], "head": e["head"]})
        A.red_move(self.st, self.only(), "fix-pending", "parked by the old rule", data={"fix": {
            "entry": e["id"], "status": "waiting", "linked": "its workflow's own files"}})
        self.tick(advance=60)
        it = self.only()
        self.assertEqual(it["state"], "leased", it["data"].get("fix"))
        self.assertIsNone(it["data"].get("fix"))

    def test_20261101T030050_695594_a_fixers_agentctl_defect_verdict_waits_on_the_issue_never_goes_back_to_a_fixer(self):
        self.tick()
        key = self.only()["data"]["key"]
        issue = A.issue_open(self.st, "[red c62653] a defect in agentctl, found by the fixer", "agentctl", None, A.epoch_now())["id"]
        wt = self.r.worktree("repo-wt-fixer", branch="repo-wt-fixer")
        lease = self.st.acquire(A.red_lease(key), "laptop:claim:fixer@" + wt, 1800, 3600,
                                meta={"kind": "claim", "worktree": wt})
        self.tick(advance=5)
        self.assertEqual(self.only()["state"], "leased")
        self.st.release(A.red_lease(key), lease["epoch"], lease["secret"],
                        outcome=f"GAVE UP: this is an agentctl defect, filed as issue {issue}; no fix for it can land in movies")
        self.tick(advance=5)
        it = self.only()
        self.assertEqual(it["state"], "blocked-external",
                         f"a red blamed on an open agentctl issue waits on that issue; got {it['state']}: "
                         f"{it['data']['history'][-1]['outcome'][:80]}")


    def test_20261103T232907_ca63b2_a_resumed_fixers_first_claim_binds_its_new_session_before_the_wrapper_has(self):
        # A resumed fixer's record carries the session it resumes (red_dispatch: `session` = resume.session); the new
        # `claude --bg --resume` session reports its own id, and until the wrapper's poll rewrites the record the
        # fixer's `red claim --fixer <record>` -- the first command of its prompt -- is refused.
        os.makedirs(A.reds_dir("2473"), exist_ok=True)
        rec = A.reds_dir("2473", "fixer-5.json")
        A.write_json(rec, {"run": 2473, "workflow": "Main", "session": None, "resumed_from": "s-resumed-from",
                           "resume": True,
                           "started": "2026-10-29T10:28:58Z", "lease": "red/a0762f14066e"})
        os.environ.update(AGENTCTL_AGENT_NAME="red-fixer-2473", AGENTCTL_RED_FIXER="2473", AGENTCTL_FIXER_RECORD=rec,
                          CLAUDE_CODE_SESSION_ID="s-the-resumed-sessions-own-id")
        try:
            rc, out = self.tool("red", "claim", "2473", "--fixer", rec, "--repo", "movies")
        finally:
            for k in ("AGENTCTL_AGENT_NAME", "AGENTCTL_RED_FIXER", "AGENTCTL_FIXER_RECORD", "CLAUDE_CODE_SESSION_ID"):
                os.environ.pop(k, None)
        self.assertNotIn("no live fixer record", out)
        self.assertEqual(rc, 0, out)

    def test_20261102T085329_930a4a_another_repos_owner_block_probes_that_repos_snapshot_not_movies(self):
        self.tick()
        it = self.only()
        self.st.update_item("red", it["id"], it["version"], {"repo": "bitcashier/core"})
        it = self.only()
        A.red_decision_block(self.st, it, {}, "hold the red as fixed by its landed fix; rule: x", self.t[0],
                             category="policy-no-rule")
        row = self.st.get(A.block_lease(it["data"]["key"]))
        probe = A.lease_meta(row)["probe"]
        self.assertEqual(probe["kind"], "red_newer_verdict")
        self.assertEqual(probe["args"].get("repo"), "bitcashier/core",
                         "probe_red_newer_verdict reads ci_state_load(a['repo'] or movies): a core red's block must carry it")


class OrphanByContentTest(RedBase):
    def test_20261104T002213_cc3b4a_a_commit_landed_under_a_new_sha_differing_only_by_a_moved_blank_line_is_landed(self):
        # movies-wt-flip-pop: 4 of 5 commits were on main by subject, author and author date; a blank line had moved in
        # the doc hunk, so patch-ids differed AND content_twin's identical-+/- lines failed: an orphan fixer was sent
        # and landing would have reverted the back-out
        self.r.write("doc.md", "head\n")
        self.r.commit("doc.md")
        self.r.push()
        wt = self.r.worktree("repo-wt-flip-pop", branch="flip-pop")
        self.r.write("doc.md", "head\nfirst para\n\nsecond para\n", at=wt)
        sha = self.r.commit("doc: the flip population", at=wt)
        self.r.write("doc.md", "head\nfirst para\nsecond para\n\n")  # the same words, the blank line moved
        date = sh(wt, "git", "log", "-1", "--format=%ad", "--date=raw", sha)
        sh(self.r.path, "git", "add", "-A")
        sh(self.r.path, "git", "commit", "-q", "-m", "doc: the flip population", f"--date={date}")
        self.r.push()
        sh(wt, "git", "fetch", "-q", "origin")
        self.assertTrue(sh(wt, "git", "cherry", "origin/main", "HEAD").startswith("+ "))
        self.assertEqual(A.cherry_landed(wt, "refs/remotes/origin/main", "HEAD"), ([sha], []))
        self.assertEqual(A.orphan_key(self.r.path, wt), ([], None))


class CloneLessRepoTest(RedReposBase):
    def test_20261102T085329_930a4a_a_clone_less_repos_red_whose_fixer_landed_is_not_offered_again(self):
        # ci-runner has no clone of bitcashier/core: red_fix_facts(None) reads no Fixes-Red, red_fix_of cannot see the
        # landed sha on main (red_sha_on_main: no repo), so every fixer's LANDED re-offers the red
        self.put("runs-bitcashier_core.json",
                 [run(9101, 801, "Main Pipeline", "main-pipeline.yml", self.sha, conclusion="failure")])
        self.put("run-9101.json", {"jobs": [{"name": "test", "status": "completed", "conclusion": "failure",
                                             "steps": [{"name": "sbt test", "conclusion": "failure"}]}],
                                   "headSha": self.sha, "url": "u", "number": 801, "status": "completed",
                                   "conclusion": "failure", "workflowName": "Main Pipeline"})
        self.put("run-9101.log", "test\tsbt test\t2026-10-28T07:14:00Z [info] - ApiSpec should x *** FAILED ***\n")
        self.others()
        (it,) = self.by_repo()[CORE]
        key = it["data"]["key"]
        lease = self.st.acquire(A.red_lease(key), "laptop:claim:fixer@/x", 1800, 3600, meta={"kind": "claim"})
        self.others(advance=5)
        self.assertEqual(self.st.item("red", it["id"])["state"], "leased")
        landed = "8f3f57201" + "0" * 31
        self.put(f"api-repos_bitcashier_core_compare_{landed}...main.json", {"status": "ahead", "ahead_by": 1})
        self.st.release(A.red_lease(key), lease["epoch"], lease["secret"], outcome=f"LANDED {landed}")
        self.others(advance=5)
        it = self.st.item("red", it["id"])
        self.assertEqual(it["state"], "fix-pending", f"{it['state']}: {it['data']['history'][-1:]}")


if __name__ == "__main__":
    unittest.main()


class OrphanBackstopTest(ReOfferBase):
    def test_20261207_a_red_parked_on_a_guessed_run_on_the_way_for_two_hours_with_nobody_on_it_goes_to_a_fixer(self):
        """Today's shape (Identity takes #752-#754, 7 h): fix-pending on `awaiting #N` -- no fix submitted -- and no holder."""
        self.tick()
        _wt, sha = self.land("fix FooSpec, no trailer")
        self.queue_run(sha, "queued")
        self.tick(advance=120)
        self.assertEqual(self.only()["state"], "fix-pending")
        self.assertFalse(self.only()["data"]["fix"]["sha"])  # a guess, not a submission
        self.tick(advance=2 * 3600)  # the awaited run never decides; nobody holds the red
        it = self.only()
        self.assertNotEqual(it["state"], "fix-pending", it["data"].get("fix"))

    def test_the_decision_is_pure_over_the_record_and_now(self):
        from agentctl.redorphan import red_orphaned
        d = {"gate": True, "opened_at": 100.0, "fix": {"sha": "", "entry": None, "awaiting": 5, "at": 200.0}}
        it = {"state": "fix-pending", "entered_at": 1000.0, "data": d}
        orphan = lambda i, **k: red_orphaned(i, **{"live_holder": False, "blocked": False, "t": 1000.0 + 901, "after": 900.0, **k})  # noqa: E731
        self.assertTrue(orphan(it))
        self.assertFalse(orphan(it, t=1000.0 + 899))
        self.assertFalse(orphan(it, live_holder=True))
        self.assertFalse(orphan(it, blocked=True))
        self.assertFalse(orphan({**it, "data": {**d, "gate": False}}))
        self.assertFalse(orphan({**it, "data": {**d, "fix": {**d["fix"], "sha": "abc"}}}))  # a submitted fix, this episode
        self.assertTrue(orphan({**it, "data": {**d, "opened_at": 300.0, "fix": {**d["fix"], "sha": "abc"}}}))  # an earlier episode's
