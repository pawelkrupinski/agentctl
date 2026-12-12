"""Check statistics (checkrecord / checklog / checksync / checkview / checkcmd): the record of a check run, the append-only
log behind a port, the sync from GitHub's runs and jobs (a fake with GitHub's shapes), the precheck logs as records, and the
view's per-check numbers: a retry, a flake, a real refusal."""
import argparse, io, json, os, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from unittest import mock
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402

def put(path, text):
    with open(path, "w") as f:
        f.write(text)


with open(os.path.join(HERE, "fixtures", "check-job-log.txt")) as _f:
    LOG = _f.read()
PRECHECK_FAIL = """precheck rebase PASS (0 s)
precheck rules PASS (1 s)
precheck lints FAIL (40 s)
    [info] - should name only files that exist *** FAILED ***
PRECHECK FAIL (41 s)
"""
PRECHECK_RATCHET = "precheck rebase PASS (0 s)\nprecheck rules FAIL (3 s)\n    new fanout row\nPRECHECK FAIL (3 s)\n"


def run(rid, branch, sha, created, conclusion="failure", attempt=1):
    return {"id": rid, "head_branch": branch, "head_sha": sha, "created_at": created, "run_attempt": attempt,
            "conclusion": conclusion, "status": "completed"}


def job(jid, name, conclusion, created, start, end, attempt=1, steps=None, runner="ci-runner-movies-2"):
    return {"id": jid, "name": name, "status": "completed", "conclusion": conclusion, "run_attempt": attempt,
            "created_at": created, "started_at": start, "completed_at": end, "runner_name": runner,
            "steps": steps if steps is not None else [{"name": "hook", "conclusion": conclusion}]}


class RecordTest(unittest.TestCase):
    def test_a_failed_jobs_log_names_the_step_that_refused_and_its_kind(self):
        steps = A.hook_steps(LOG)
        self.assertEqual([s for s, _, _ in steps], ["driftguards", "nosync", "lints", "sbt", "itrest"])
        self.assertEqual(A.refused_step(steps), "sbt")
        self.assertEqual((A.step_kind("sbt"), A.step_kind("nosync"), A.step_kind("lints")),
                         ("red_test", "red_ratchet", "red_ratchet"))

    def test_outcome_reads_conclusion_steps_and_notes(self):
        self.assertEqual(A.job_outcome("success"), "pass")
        self.assertEqual(A.job_outcome("cancelled"), "cancelled")
        self.assertEqual(A.job_outcome("timed_out"), "infra")
        self.assertEqual(A.job_outcome("failure", failed_step=None), "infra", "no step failed: the runner went")
        self.assertEqual(A.job_outcome("failure", failed_step="hook", note="The runner has received a shutdown signal"), "infra")
        self.assertEqual(A.job_outcome("failure", failed_step="hook", note="the pre-push checks ran past 80 minutes and were stopped"),
                         "infra", "the landing check's time cap is infra, not a test red")
        self.assertEqual(A.job_outcome("failure", refused="nosync", failed_step="hook"), "red_ratchet")
        self.assertEqual(A.job_outcome("failure", refused="sbt", failed_step="hook"), "red_test")

    def test_a_job_becomes_a_record_with_its_queue_runtime_runner_and_change(self):
        r = run(7, "check/batch-abc", "a" * 40, "2026-12-03T10:00:00Z")
        j = job(1, "check (rest)", "success", "2026-12-03T10:00:00Z", "2026-12-03T10:02:00Z", "2026-12-03T10:12:00Z")
        rec = A.job_record("precommit-check.yml", r, j)
        self.assertEqual((rec["key"], rec["id"], rec["scope"], rec["outcome"], rec["queue_s"], rec["duration_s"], rec["host"]),
                         ("gh:7:1:1", "batch-abc", "landing", "pass", 120.0, 600.0, "ci-runner-movies-2"))
        self.assertIsNone(A.job_record("w", r, {**j, "conclusion": "skipped"}))
        self.assertIsNone(A.job_record("w", r, {**j, "status": "in_progress"}))
        self.assertEqual(A.check_scope("main"), "main")

    def test_a_precheck_key_names_the_host_that_wrote_it_so_two_hosts_never_share_one(self):
        laptop = A.precheck_records("e1", PRECHECK_FAIL, 1000.0, "sync")
        server = A.precheck_records("e1", PRECHECK_FAIL, 1000.0, "server")
        self.assertTrue(laptop[0]["key"].startswith("precheck:e1:"))  # the laptop's keys, already shipped, stay as they were
        self.assertTrue(server[0]["key"].startswith("precheck:server:e1:"))
        self.assertFalse({r["key"] for r in laptop} & {r["key"] for r in server})

    def test_the_precheck_log_gives_each_step_and_which_one_refused(self):
        recs = A.precheck_records("e1", PRECHECK_FAIL, 1000.0, "sync", "f" * 40)
        self.assertEqual([(r["check"], r["outcome"], r["duration_s"]) for r in recs],
                         [("rebase", "pass", 0.0), ("rules", "pass", 1.0), ("lints", "red_test", 40.0)])
        self.assertEqual((recs[-1]["end"], recs[-1]["refused"]), (1000.0, "lints"))
        self.assertEqual(A.precheck_records("e2", PRECHECK_RATCHET, 1.0, "sync")[-1]["outcome"], "red_ratchet")
        unchecked = A.precheck_records("e3", "precheck rebase PASS (0 s)\nPRECHECK UNCHECKED: lints (21 s)\n", 5.0, "sync")
        self.assertEqual(unchecked[-1]["outcome"], "infra")


class LogTest(unittest.TestCase):
    def contract(self, log):
        r = {"key": "k1", "end": 10.0}
        self.assertEqual(log.append([r, r, {"key": "k2", "end": 1.0}]), 2)
        self.assertEqual(log.append([r]), 0, "a record is kept once")
        self.assertEqual(log.keys(), {"k1", "k2"})
        self.assertEqual([x["key"] for x in log.read(5.0)], ["k1"])

    def test_in_memory_and_file_logs_keep_the_same_contract(self):
        self.contract(A.InMemoryCheckLog())
        self.contract(A.FileCheckLog(os.path.join(tempfile.mkdtemp(), "c", "checks.jsonl")))

    def test_the_file_log_skips_a_torn_line(self):
        p = os.path.join(tempfile.mkdtemp(), "checks.jsonl")
        with open(p, "w") as f:
            f.write('{"key": "a", "end": 1}\n{"key": "b", "en')
        self.assertEqual(A.FileCheckLog(p).keys(), {"a"})


def source():
    runs = {"precommit-check.yml": [
        run(10, "check/c1", "s1", "2026-12-03T09:00:00Z"), run(11, "check/c1", "s1", "2026-12-03T09:30:00Z", "success"),
        run(12, "check/c2", "s2", "2026-12-03T10:00:00Z")]}
    jobs = {10: [job(100, "check (rest)", "failure", "2026-12-03T09:00:00Z", "2026-12-03T09:01:00Z", "2026-12-03T09:11:00Z")],
            11: [job(110, "check (rest)", "success", "2026-12-03T09:30:00Z", "2026-12-03T09:30:30Z", "2026-12-03T09:40:30Z")],
            12: [job(120, "check (rest)", "failure", "2026-12-03T10:00:00Z", "2026-12-03T10:00:10Z", "2026-12-03T10:05:10Z"),
                 job(121, "plan", "skipped", "2026-12-03T10:00:00Z", None, None)]}
    return A.InMemoryCheckRunSource(runs, jobs, {100: LOG.replace("sbt", "nosync"), 120: LOG})


class SyncTest(unittest.TestCase):
    def sync(self, src, log, **kw):
        return A.check_sync(src, log, 0.0, lambda s: None, workflows=("precommit-check.yml",), **kw)

    def test_runs_become_records_with_the_refusing_step_and_hook_steps(self):
        log = A.InMemoryCheckLog()
        said = self.sync(source(), log)
        self.assertEqual((said["runs"], said["pending"]), (3, 0))
        by = {r["key"]: r for r in log.read()}
        self.assertEqual(by["gh:12:1:120"]["refused"], "sbt")
        self.assertEqual(by["gh:12:1:120"]["outcome"], "red_test")
        self.assertEqual((by["gh:10:1:100"]["outcome"], by["gh:10:1:100"]["refused"]), ("red_ratchet", "nosync"), "that log's failing step is a ratchet")
        self.assertIn("step:gh:12:1:120:itrest", by)
        self.assertNotIn("gh:12:1:121", by, "a skipped job is no check")

    def test_a_second_sync_reads_nothing_new_and_a_budget_goes_on_the_next_call(self):
        src, log = source(), A.InMemoryCheckLog()
        self.assertEqual(self.sync(src, log, run_budget=2)["pending"], 1)
        n = len(src.calls)
        self.assertEqual(self.sync(src, log, run_budget=2)["pending"], 0)
        self.assertEqual(self.sync(src, log)["new"], 0)
        self.assertEqual(sum(c.startswith("jobs") for c in src.calls[n:]), 1 + 0, "only the left-over run's jobs, then none")

    def test_the_log_budget_bounds_the_failed_jobs_logs_read(self):
        src = source()
        self.sync(src, A.InMemoryCheckLog(), log_budget=1, step_log_budget=0)
        self.assertEqual(sum(c.startswith("log") for c in src.calls), 1)


def rec(key, check, outcome, start, sha="s", workflow="precommit-check.yml", dur=600.0, queue=60.0, level="job"):
    return {"key": key, "check": check, "outcome": outcome, "start": start, "end": start + dur, "sha": sha,
            "workflow": workflow, "duration_s": dur, "queue_s": queue, "level": level, "id": "c"}


class ViewTest(unittest.TestCase):
    RECS = [rec("a1", "check (rest)", "red_test", 1000, "s1"), rec("a2", "check (rest)", "pass", 2000, "s1"),
            rec("b1", "check (rest)", "red_ratchet", 3000, "s2"), rec("c1", "check (rest)", "infra", 4000, "s3", dur=60),
            rec("d1", "precheck-x", "pass", 5000, "s4", workflow="precheck", dur=30, queue=None),
            rec("e1", "sbt", "red_test", 1000, "s1", level="step", dur=100)]

    def test_a_red_answered_by_a_pass_on_the_same_sha_is_a_flake_not_a_real_refusal(self):
        retried, flakes = A.retried_and_flakes(self.RECS)
        self.assertEqual(flakes, {"a1"})
        self.assertEqual(retried, {"a1"}, "only a1 has a later attempt on its sha")

    def test_per_check_counts_rates_durations_hours_and_queue(self):
        row = A.check_report(self.RECS)["checks"]["precommit-check/check (rest)"]
        self.assertEqual((row["n"], row["red_test"], row["red_ratchet"], row["infra"], row["flake"], row["real_red"]),
                         (4, 1, 1, 1, 1, 1))
        self.assertAlmostEqual(row["flake_rate"], 0.25)
        self.assertAlmostEqual(row["infra_rate"], 0.25)
        self.assertEqual((row["p50_s"], row["p90_s"]), (600.0, 600.0))
        self.assertAlmostEqual(row["hours"], (600 * 3 + 60) / 3600)
        self.assertAlmostEqual(row["queue_hours"], 240 / 3600)

    def test_hook_steps_are_listed_only_on_request_and_the_window_cuts(self):
        self.assertNotIn("precommit-check/pre-push sbt", A.check_report(self.RECS)["checks"])
        self.assertIn("precommit-check/pre-push sbt", A.check_report(self.RECS, steps=True)["checks"])
        self.assertEqual(A.check_report(self.RECS, since=4500)["records"], 1)

    def test_the_top_sinks_and_refusers_and_the_weekly_line(self):
        rep = A.check_report(self.RECS)
        self.assertEqual(A.top_time_sinks(rep)[0][0], "precommit-check/check (rest)")
        self.assertEqual(A.top_refusers(rep, min_n=2)[0][:2], ("precommit-check/check (rest)", 1))
        self.assertEqual(rep["weekly"][0]["week"], "1970-W01")
        self.assertIn("precommit-check/check (rest)", A.render_check_tsv(rep))
        self.assertIn("real refusers", A.render_check_text(rep))


class StepTimesTest(unittest.TestCase):
    """The per-step time of the landing path: the precheck's steps and the pre-push hook's (the next landing-speed lane's input)."""
    def recs(self):
        pre = [{**rec(f"p{i}:{n}", n, o, 1000 + i, dur=d, queue=None), "source": "precheck", "workflow": "precheck"}
               for i, (n, o, d) in enumerate([("lints", "pass", 60.0), ("lints", "pass", 100.0), ("lints", "red_test", 300.0),
                                              ("rules", "pass", 3.0)])]
        hook = [{**rec(f"h{i}", "sbt", "pass", 2000 + i, dur=d, queue=None, level="step"), "source": "hook"} for i, d in enumerate((200.0, 400.0))]
        return pre + hook + [{**rec("g", "check (sbt)", "pass", 2000), "source": "gh"}]

    def test_a_step_view_gives_n_p50_p90_total_and_reds_per_step_of_one_source(self):
        pre = A.step_report(self.recs(), 0.0, "precheck")
        self.assertEqual(pre["lints"], {"n": 3, "p50": 100.0, "p90": 300.0, "total_s": 460.0, "red": 1})
        self.assertEqual(list(pre), ["lints", "rules"], "by total seconds, largest first")
        self.assertEqual(A.step_report(self.recs(), 0.0, "hook")["sbt"]["total_s"], 600.0)
        self.assertEqual(A.step_report(self.recs(), 2500.0, "precheck"), {}, "the window cuts")

    def test_analyze_type_precheck_prints_the_precheck_steps_and_check_adds_the_hook_steps(self):
        log = A.InMemoryCheckLog()
        log.append(self.recs())
        a = argparse.Namespace(since=0, backfill_days=0, no_sync=True, steps=False, verdict=False, json=False, tsv=False,
                               source="local", type="precheck")
        out = []
        A.cmd_check_analyze(a, lambda: 1796300000.0, log, source(), lambda s: None, "sync", say=out.append)
        self.assertIn("precheck steps", out[-1])
        self.assertIn("lints  3  1.7m  5.0m  7.7m", out[-1])
        a.type = "check"
        out.clear()
        A.cmd_check_analyze(a, lambda: 1796300000.0, log, source(), lambda s: None, "sync", say=out.append)
        self.assertIn("hook steps", out[-1])
        self.assertIn("sbt  2", out[-1])


class CommandTest(unittest.TestCase):
    def test_analyze_syncs_then_reports_and_a_no_sync_run_only_reads(self):
        log = A.InMemoryCheckLog()
        d = tempfile.mkdtemp()
        put(os.path.join(d, "20261203-015110-movies-x-abc.log"), PRECHECK_FAIL)
        a = argparse.Namespace(since=0, backfill_days=0, no_sync=False, steps=False, verdict=False, json=False, tsv=True, source="auto")
        out = io.StringIO()
        with redirect_stdout(out):
            A.cmd_check_analyze(a, lambda: 1796300000.0, log, source(), lambda s: None, "sync", precheck_dirs=[d])
        self.assertIn("precheck/lints", out.getvalue())
        self.assertIn("precommit-check/check (rest)", out.getvalue())
        n = len(log.keys())
        a.no_sync = True
        A.cmd_check_analyze(a, lambda: 1796300000.0, log, source(), lambda s: None, "sync", say=lambda s: None)
        self.assertEqual(len(log.keys()), n)

    def test_precheck_logs_are_read_by_entry_id_from_each_directory(self):
        d = tempfile.mkdtemp()
        put(os.path.join(d, "20261203-015110-movies-x-abc.log"), PRECHECK_FAIL)
        put(os.path.join(d, "agentctl-precheck-20261122-131615-movies-y-def.precheck.out"), PRECHECK_RATCHET)
        put(os.path.join(d, "unrelated.log"), PRECHECK_FAIL)
        ids = {r["id"] for r in A.precheck_log_records([d], "sync")}
        self.assertEqual(ids, {"20261203-015110-movies-x-abc", "20261122-131615-movies-y-def"})


def landing(key, check, outcome, start, sha, cid, source="hook", dur=100.0):
    return {"key": key, "check": check, "outcome": outcome, "start": start, "end": start + dur, "sha": sha, "id": cid,
            "workflow": "precommit-check.yml", "scope": "landing", "level": "step" if source == "hook" else "job",
            "source": source, "duration_s": dur, "queue_s": None}


DAY = 86400.0
NOW = 20 * DAY
# one change "movies-a": sbt refused (sha s1), fixed by code (s2) | nosync refused (s1), fixed by a baseline only (s2) |
# jsquality refused then passed on the SAME sha (a flake) | stampcarry refused and never re-checked (dropped)
HISTORY = [landing("a1", "sbt", "red_test", DAY, "s1", "20261201-100000-movies-a-aaaaaa"),
           landing("a2", "sbt", "pass", 2 * DAY, "s2", "20261202-100000-movies-a-bbbbbb"),
           landing("b1", "nosync", "red_ratchet", DAY, "s1", "20261201-100000-movies-a-aaaaaa"),
           landing("b2", "nosync", "pass", 2 * DAY, "s3", "20261202-100000-movies-a-bbbbbb"),
           landing("c1", "jsquality", "red_ratchet", DAY, "s1", "20261201-100000-movies-a-aaaaaa"),
           landing("c2", "jsquality", "pass", DAY + 600, "s1", "20261201-100000-movies-a-aaaaaa"),
           landing("d1", "stampcarry", "red_ratchet", DAY, "s1", "20261201-100000-movies-a-aaaaaa"),
           landing("e1", "itrest", "infra", DAY, "s1", "20261201-100000-movies-a-aaaaaa"),
           landing("p1", "pass-only", "pass", DAY, "s1", "20261201-100000-movies-a-aaaaaa")]
DIFFS = {("s1", "s2"): ["worker/src/main/Foo.scala"]}


def paths(base, head):
    return DIFFS.get((base, head), ["test/resources/nosync-baseline.tsv"])


def NO_TREES(sha):
    """Every commit has a tree of its own: no refusal is cleared by an identical tree."""
    return "tree-of-" + sha


def trees_of(**same):
    """A tree lookup in which the commits named share their tree: trees_of(s1="T", s3="T")."""
    return lambda sha: same.get(sha, "tree-of-" + sha)


class FollowupTest(unittest.TestCase):
    def test_a_refusal_is_cleared_fixed_by_code_fixed_by_bookkeeping_or_dropped(self):
        by = {f["check"]: f["outcome"] for f in A.followup_records(HISTORY, NOW, paths, NO_TREES)}
        self.assertEqual(by, {"sbt": "fix_code", "nosync": "fix_bookkeeping", "jsquality": "cleared", "stampcarry": "dropped"})

    def test_a_young_refusal_waits_and_an_infra_failure_is_no_refusal(self):
        young = [landing("y", "sbt", "red_test", NOW - 3600, "s9", "20261203-100000-movies-z-cccccc")]
        self.assertEqual(A.followup_records(young, NOW, paths, NO_TREES), [])
        self.assertEqual([f for f in A.followup_records(HISTORY, NOW, paths, NO_TREES) if f["check"] == "itrest"], [])

    def test_bookkeeping_is_baselines_stamps_snapshots_and_an_empty_diff_but_never_an_unreadable_one(self):
        self.assertTrue(A.bookkeeping_only(["test/resources/x-baseline.tsv", "test/resources/identity-stamp-carry.tsv"]))
        self.assertTrue(A.bookkeeping_only([]))
        self.assertFalse(A.bookkeeping_only(None))
        self.assertFalse(A.bookkeeping_only(["a/B.scala", "x-baseline.tsv"]))

    def test_followups_are_recorded_once_and_the_view_does_not_count_them_as_checks(self):
        log = A.InMemoryCheckLog()
        log.append(HISTORY)
        self.assertEqual(len(A.followup_sync(log, NOW, paths, NO_TREES)), 4)
        self.assertEqual(A.followup_sync(log, NOW, paths, NO_TREES), [], "recorded once")
        self.assertNotIn("precommit-check/pre-push followup", A.check_report(log.read(), steps=True)["checks"])


class ShardFollowupTest(unittest.TestCase):
    CID = "20261201-100000-movies-a-aaaaaa"

    def outcomes(self, *rows):
        recs = [landing(k, c, o, DAY + i, sha, self.CID, source="job") for i, (k, c, o, sha) in enumerate(rows)]
        return [(f["check"], f["outcome"]) for f in A.followup_records(recs, NOW, paths, NO_TREES)]

    def test_a_shard_red_is_not_cleared_by_another_shard_passing_in_the_same_run(self):
        got = self.outcomes(("r1", "check (identity 1/4)", "red_test", "s1"), ("r2", "check (identity 2/4)", "pass", "s1"),
                            ("r3", "check (identity 3/4)", "pass", "s1"))
        self.assertEqual(got, [("check (identity 1/4)", "dropped")])

    def test_a_shard_red_then_the_same_shard_green_on_the_same_sha_is_a_flake(self):
        got = self.outcomes(("r1", "check (identity 1/4)", "red_test", "s1"), ("r2", "check (identity 2/4)", "pass", "s1"),
                            ("r3", "check (identity 1/4)", "pass", "s1"))
        self.assertEqual(got, [("check (identity 1/4)", "cleared")])
        self.assertEqual(A.followup_records([landing("r1", "check (identity 1/4)", "red_test", DAY, "s1", self.CID, source="job")],
                                            NOW, paths, NO_TREES)[0]["ckey"], "job:check (identity)", "coverage stays folded")


class VerdictTest(unittest.TestCase):
    def table(self):
        recs = HISTORY + A.followup_records(HISTORY, NOW, paths, NO_TREES)
        return {r["check"]: r for r in A.verdict(recs, 0.0, NOW)["rows"]}

    def test_catches_flakes_counterfactual_and_the_recommendation_per_check(self):
        t = self.table()
        sbt, nosync, js, stamp = t["hook:sbt"], t["hook:nosync"], t["hook:jsquality"], t["hook:stampcarry"]
        self.assertEqual((sbt["catches"], sbt["covered_by"] is not None), (1, True))
        self.assertGreater(sbt["main_reds_per_week"], 0)
        self.assertEqual(sbt["silent_per_week"], 0)
        self.assertEqual((nosync["catches"], nosync["fix_bookkeeping"]), (0, 1), "a bookkeeping fix is no catch")
        self.assertEqual((js["catches"], js["flake_rate"]), (0, 1.0))
        self.assertEqual((stamp["catches"], stamp["covered_by"]), (1, None))
        self.assertGreater(stamp["silent_per_week"], 0, "nothing runs it after landing: a silent escape")
        self.assertEqual(stamp["recommendation"], "keep")
        self.assertEqual(sbt["recommendation"], "keep", "100 catches per 100 changes")
        self.assertTrue(t["hook:itrest"]["n"] == 1 and t["hook:itrest"]["catches"] == 0, "infra is no catch")

    def test_a_check_moved_to_main_says_so_whatever_its_numbers(self):
        # the owner, 2026-12-03: the snapshot stamp, the drift guards, ... left the landing path for Main's rows; identity,
        # itidentity, itrest and eslint came back 2026-12-06 and are judged again (never "moved")
        t = self.table()
        self.assertEqual(A.MOVED_TO_MAIN["hook:snapshot"], "2026-12-03")
        for back in ("hook:identity", "hook:itidentity", "hook:itrest", "hook:eslint"):
            self.assertNotIn(back, A.MOVED_TO_MAIN)
        self.assertFalse(t["hook:itrest"]["recommendation"].startswith("moved"), "judged on its numbers again")
        self.assertTrue(all(A.CHECK_COVERAGE[k].startswith("main:") for k in A.MOVED_TO_MAIN), "moved where Main runs it")

    def test_a_decided_check_shows_the_owners_decision_not_the_mechanical_call(self):
        # the owner, 2026-12-06: itrest runs before landing again; the mechanical call would say "move to main after landing"
        t = self.table()
        row = t["hook:itrest"]
        self.assertTrue(row["recommendation"].startswith("decided: before landing (owner 2026-12-06)"), row["recommendation"])
        self.assertNotIn("move to main", row["recommendation"])
        self.assertEqual(t["hook:sbt"]["recommendation"], "keep", "an undecided check is still judged on its numbers")

    def test_a_decided_check_is_flagged_only_when_its_numbers_cross_the_threshold(self):
        before, main = A.OWNER_DECISIONS["hook:itrest"], A.OWNER_DECISIONS["hook:snapshot"]
        self.assertEqual(A.stale_reason(before, 2.2, 0, 0.0, 3.0), "", "still catching")
        self.assertEqual(A.stale_reason(before, 0.2, 0, 0.0, 1.0), "", "under two weeks says nothing")
        self.assertEqual(A.stale_reason(before, 0.2, 1, 0.0, 3.0), "", "an escape keeps it")
        self.assertIn("0.2 catches/100 < 0.5 with 0 escapes over 3.0 weeks", A.stale_reason(before, 0.2, 0, 0.0, 3.0))
        self.assertEqual(A.stale_reason(main, 1.4, 0, 0.0, 3.0), "")
        self.assertIn("silent escape", A.stale_reason(main, 1.4, 0, 0.5, 3.0))
        self.assertIn("decision may be stale", self.table()["hook:itrest"]["recommendation"], "0 catches over 19 days")

    def test_the_decisions_seeded_from_2026_12_06_and_2026_12_03(self):
        for key in ("hook:identity", "hook:itidentity", "hook:itrest", "hook:eslint"):
            self.assertEqual(A.OWNER_DECISIONS[key].placement, "before landing", key)
        for key in ("hook:drift", "hook:actionlint", "hook:snapshot", "hook:driftguards", "hook:identitydrift"):
            self.assertEqual(A.OWNER_DECISIONS[key].placement, "main after landing", key)
        self.assertEqual(A.OWNER_DECISIONS["precheck:rules"].placement, "keep")
        self.assertTrue(set(A.OWNER_DECISIONS) <= set(A.CHECK_COVERAGE), "a decision is about a mapped check")

    def test_a_fail_fast_step_is_dropped_only_when_its_catches_save_less_than_it_costs(self):
        self.assertEqual(A.fail_fast_value_s("precheck:rules", 3), 3 * 304.0)
        self.assertIsNone(A.fail_fast_value_s("precheck:lints", 3), "short-circuits nothing")
        row = {"check": "precheck:rules", "decision": None, "catches": 0, "catches_per_100": 0.0, "silent_per_week": 0.0, "n": 50,
               "covered_by": "landing:the landing check", "cost_s": 600.0}
        self.assertTrue(A.recommendation({**row, "fail_fast_saved_s": 1200.0}).startswith("keep: fail-fast"))
        self.assertTrue(A.recommendation({**row, "fail_fast_saved_s": 0.0}).startswith("drop: fail-fast"))
        self.assertEqual(A.recommendation({**row, "check": "precheck:lints", "fail_fast_saved_s": None}), "drop")

    def test_catches_per_100_changes_and_the_text(self):
        t = self.table()
        self.assertAlmostEqual(t["hook:sbt"]["catches_per_100"], 100.0)
        self.assertIn("hook:sbt", A.render_verdict(A.verdict(HISTORY + A.followup_records(HISTORY, NOW, paths, NO_TREES), 0.0, NOW)))
        self.assertTrue(A.verdict([], 0.0, NOW)["rows"] == [])


class CoverageTest(unittest.TestCase):
    def test_every_check_of_movies_pre_push_registry_has_a_row(self):
        import pwd
        movies = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "projects", "movies")  # the tests run in a hermetic HOME
        if not os.path.exists(os.path.join(movies, "scripts", "pre_push.py")):
            self.skipTest("no movies checkout here")
        import subprocess
        out = subprocess.run([sys.executable, "-c", "import sys;sys.path[:0]=['scripts/lib','scripts'];"
                              "from pre_push_hook.checks.pre_push_registry import CHECKS;print(' '.join(CHECKS))"],
                             cwd=movies, capture_output=True, text=True)
        if out.returncode != 0:
            self.skipTest("the registry is not importable here")
        self.assertEqual(A.checks_without_a_row(out.stdout.split()), [], "a new pre-push check needs a row in checkcoverage.CHECK_COVERAGE")

    def test_every_row_says_where_the_check_runs_again(self):
        for key, value in A.CHECK_COVERAGE.items():
            self.assertRegex(value, r"^(main:|landing:|none)", key)
        self.assertEqual(A.coverage_key("step", "hook", "sbt"), "hook:sbt")
        self.assertEqual(A.coverage_key("job", "gh", "check (identity 3/4)"), "job:check (identity)")
        self.assertEqual(A.coverage_key("job", "gh", "check (area)"), "job:check (area)")
        self.assertEqual(A.coverage_key("job", "gh", "check (area 2/2)"), "job:check (area)")
        self.assertTrue(A.CHECK_COVERAGE["job:check (area)"].startswith("main:"), "area is mapped to Main")
        self.assertNotIn("job:check (area)", A.MOVED_TO_MAIN, "area runs before landing")
        self.assertIn("e2e (corpus)", A.MAIN_JOBS["job:check (area)"])
        self.assertEqual(A.coverage_key("job", "gh", "leg (poland) / takes-drift-2 (poland)"), "job:drift")


class EventsTest(unittest.TestCase):
    def synced(self):
        log = A.InMemoryCheckLog()
        A.check_sync(source(), log, 0.0, lambda s: None, workflows=("precommit-check.yml",))
        return log

    def test_a_record_becomes_a_line_with_its_own_time_and_what_a_stats_query_groups_by(self):
        line = next(A.check_event(r) for r in self.synced().read() if r["key"] == "gh:12:1:120")
        self.assertEqual((line["record"], line["source"], line["source_of"], line["_time"][:10]), ("agentctl.check", "agentctl", "gh", "2026-12-03"))
        self.assertEqual((line["ckey"], line["change"], line["covered"]), ("job:check (rest)", "c2", "main"))

    def test_shipping_posts_each_record_once_and_a_store_out_of_reach_keeps_them_pending(self):
        log, store, noted = self.synced(), A.InMemoryLogStore(up=False), A.InMemoryShippedKeys()
        events = [A.check_event(r) for r in log.read()]
        self.assertEqual(A.ship(events, store, noted), {"shipped": 0, "pending": len(events)})
        store.up = True
        self.assertEqual(A.ship(events, store, noted), {"shipped": len(events), "pending": 0})
        self.assertEqual(A.ship(events, store, noted)["shipped"], 0, "nothing is shipped twice")
        self.assertEqual(len(store.lines), len(events))

    def test_a_lost_note_replays_without_duplicates_because_the_store_is_asked_for_its_keys(self):
        events = [A.check_event(r) for r in self.synced().read()]
        store = A.InMemoryLogStore()
        A.ship(events, store, A.InMemoryShippedKeys())
        A.ship(events, store, A.InMemoryShippedKeys())
        self.assertEqual(len(store.lines), len(events))

    def test_a_store_that_fails_midway_keeps_the_rest_pending(self):
        events = [{"key": f"k{i}", "record": "agentctl.check", "_time": "2026-12-03T10:00:00Z"} for i in range(A.SHIP_BATCH + 3)]
        store, noted = A.InMemoryLogStore(), A.InMemoryShippedKeys()
        store.fail_after = A.SHIP_BATCH
        out = A.ship(events, store, noted)
        self.assertEqual((out["shipped"], out["pending"], len(noted.read())), (A.SHIP_BATCH, 3, A.SHIP_BATCH))

    def test_a_backlog_that_stands_for_hours_warns_on_the_status_page_and_clears_when_shipped(self):
        events = [{"key": f"k{i}", "record": "agentctl.check", "_time": "2026-12-03T10:00:00Z"} for i in range(3)]
        store, noted, lag, hour = A.InMemoryLogStore(up=False), A.InMemoryShippedKeys(), A.InMemoryShipLag(), 3600.0
        A.ship(events, store, noted, lag=lag, now=1000.0)
        self.assertIsNone(A.lag_warning(lag.read(), 1000.0 + hour), "an hour behind is a delay, not an alarm")
        A.ship(events, store, noted, lag=lag, now=1000.0 + 7 * hour)
        warning = A.lag_warning(lag.read(), 1000.0 + 7 * hour) or ""
        self.assertIn("SHIPPING BEHIND: 3 event(s)", warning)
        self.assertIn("ssh -fN monitoring-1", warning)
        self.assertIn("no live ssh master", warning)
        store.up = True
        A.ship(events, store, noted, lag=lag, now=1000.0 + 8 * hour)
        self.assertIsNone(A.lag_warning(lag.read(), 1000.0 + 20 * hour))

    def test_a_store_that_refuses_is_reported_with_its_reason_and_keeps_the_backlog(self):
        events = [{"key": f"k{i}", "record": "agentctl.check", "_time": "2026-12-03T10:00:00Z"} for i in range(2)]
        store, noted, lag = A.InMemoryLogStore(), A.InMemoryShippedKeys(), A.InMemoryShipLag()
        store.fail_after = 0
        A.ship(events, store, noted, lag=lag, now=0.0)
        self.assertEqual((lag.read()["pending"], noted.read()), (2, set()))
        self.assertIn("post failed: store refused", A.lag_warning(lag.read(), 7 * 3600.0) or "")

    def test_the_stored_text_lines_read_back_as_the_records_they_were(self):
        store = A.InMemoryLogStore()
        recs = self.synced().read()
        A.ship([A.check_event(r) for r in recs], store, A.InMemoryShippedKeys())
        back = {r["key"]: r for r in map(A.event_record, store.events(A.CHECK_RECORDS, 0.0))}
        want = next(r for r in recs if r["key"] == "gh:12:1:120")
        for k in ("source", "outcome", "refused", "start", "end", "duration_s", "queue_s", "run_id", "attempt", "check", "id"):
            self.assertEqual(back["gh:12:1:120"][k], want[k], k)

    def test_analyze_reads_the_store_and_agrees_with_the_local_log_and_falls_back_when_it_is_out_of_reach(self):
        log, store, noted = self.synced(), A.InMemoryLogStore(), A.InMemoryShippedKeys()
        a = argparse.Namespace(since=0, backfill_days=0, no_sync=True, steps=False, verdict=True, json=True, tsv=False, source="auto")
        said = []
        A.cmd_check_analyze(a, lambda: 1796300000.0, log, source(), lambda s: None, "sync", said.append, store=store, shipped=noted)
        store.up = False
        A.cmd_check_analyze(a, lambda: 1796300000.0, log, source(), lambda s: None, "sync", said.append, store=store, shipped=noted)
        self.assertEqual(said[2], said[5], "the same verdict from the store and from the local log")
        self.assertIn("source: VictoriaLogs", said[1])
        self.assertIn("local check log", said[4])

    def test_a_closed_drift_red_is_a_line_and_an_open_one_waits(self):
        reds = [{"id": "r1", "state": "verified", "entered_at": 5000.0, "data": {"jobs": ["takes-drift-1"], "opened_at": 1000.0, "last_run": {"headSha": "a" * 40}}},
                {"id": "r2", "state": "open", "entered_at": 5000.0, "data": {"jobs": ["takes-drift-1"], "opened_at": 1000.0}}]
        lines = A.drift_events(reds, 9000.0)
        self.assertEqual([(l["key"], l["record"]) for l in lines], [("drift:r1", "agentctl.drift_red")])

    def test_a_followup_is_its_own_record_kind(self):
        f = A.followup_records(HISTORY, NOW, paths, NO_TREES)[0]
        self.assertEqual(A.check_event(f)["record"], "agentctl.check_followup")

    def test_the_source_reads_the_files_two_attempts_differ_in(self):
        src = A.InMemoryCheckRunSource({}, {}, diffs={("a", "b"): ["x"]})
        self.assertEqual((src.changed_paths("o/r", "a", "b"), src.changed_paths("o/r", "a", "c")), (["x"], None))


class QueueEventsTest(unittest.TestCase):
    def trace(self, terminal=True):
        mv = [("queued", 0, "land"), ("checking", 100, "start"), ("rejected", 400, "checks-failed"), ("queued", 500, "re-land"),
              ("checking", 600, "start"), ("landed" if terminal else "checked", 900, "pushed")]
        events = [{"at": at, "seq": i, "kind": "move", "item_type": "change", "item_id": "c1", "from_state": mv[i - 1][0] if i else None,
                   "to_state": to, "cause": cause, "actor": "a", "origin": "own", "dedupe": str(i)} for i, (to, at, cause) in enumerate(mv)]
        return A.traces(events, 1000.0, "change")[("change", "c1")]

    def test_every_closed_segment_is_a_line_with_its_state_cause_and_batch_and_the_open_one_is_not(self):
        lines = A.segment_events(self.trace(terminal=False), "b7")
        self.assertEqual([(l["state"], l["cause"], l["duration_s"], l["batch"]) for l in lines][:2], [("queued", "land", 100.0, "b7"), ("checking", "start", 300.0, "b7")])
        self.assertTrue(all(l["key"].startswith("seg:c1:") for l in lines))
        self.assertNotIn("checked", [l["state"] for l in lines], "the stay still going has no duration yet")

    def test_a_change_that_ended_has_one_lead_time_with_its_rechecks_and_refusals_and_a_live_one_has_none(self):
        lead = A.lead_event(self.trace(), "b7")
        self.assertEqual((lead["lead_s"], lead["outcome"], lead["rechecks"], lead["refusals"], lead["key"]), (900.0, "landed", 1, 1, "lead:c1"))
        self.assertIsNone(A.lead_event(self.trace(terminal=False), "b7"))

    def test_the_report_is_the_same_from_stored_text_lines_and_from_the_lines_built_locally(self):
        built = A.queue_events([self.trace()], {"c1": "b7"}) + [A.depth_event([{"state": "queued", "entered_at": 100.0}], 1000.0)]
        store, noted = A.InMemoryLogStore(), A.InMemoryShippedKeys()
        A.ship(built, store, noted, records=A.QUEUE_RECORDS)
        rep = A.queue_report(built, 0.0, 1000.0)
        self.assertEqual(A.queue_report(store.events(A.QUEUE_RECORDS, 0.0), 0.0, 1000.0)["lead"], rep["lead"])
        self.assertEqual((rep["changes"], rep["depth"]["depth"], rep["depth"]["oldest_s"]), (1, 1, 900.0))
        self.assertEqual(rep["waiting_by_cause"]["queued: land"]["total"], 100.0)

    def test_a_job_keeps_the_label_it_queued_for(self):
        self.assertEqual(A.runner_label({"labels": ["self-hosted", "Linux", "movies-measure"]}), "movies-measure")


class FakePost:
    """The HTTPS leaf's fake: answers the queued statuses (an OSError instance is raised), records each request."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, url, body, headers):
        self.requests.append((url, body, headers))
        a = self.answers.pop(0) if self.answers else 200
        if isinstance(a, Exception):
            raise a
        return a


class UrllibPostTest(unittest.TestCase):
    """The network leaf against a real local server: statuses come back as numbers, a redirect is not followed, a dead port is an OSError."""

    def serve(self, status):
        import http.server, threading
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, self.headers.get("Authorization"), self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(status)
                self.send_header("Location", "http://127.0.0.1:9/signin")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}/insert/jsonline", seen

    def test_statuses_are_returned_and_the_request_carries_the_bearer_and_body(self):
        for status in (204, 401, 503):
            url, seen = self.serve(status)
            self.assertEqual(A.urllib_post(url, b'{"a":1}', {"Authorization": "Bearer t"}), status)
            self.assertEqual(seen, [("/insert/jsonline", "Bearer t", b'{"a":1}')])

    def test_a_redirect_is_returned_not_followed(self):
        url, seen = self.serve(302)
        self.assertEqual(A.urllib_post(url, b"x", {}), 302)
        self.assertEqual(len(seen), 1)

    def test_an_unreachable_host_is_an_oserror(self):
        with self.assertRaises(OSError):
            A.urllib_post("http://127.0.0.1:9/insert/jsonline", b"x", {})


class HttpsInsertStoreTest(unittest.TestCase):
    EVENTS = [{"key": f"k{i}", "record": "agentctl.check", "_time": "2026-12-03T10:00:00Z"} for i in range(3)]

    def store(self, *answers, reads_up=False):
        post, pauses = FakePost(*answers), []
        return A.HttpsInsertStore(post, "tok-123", A.InMemoryLogStore(up=reads_up), pauses.append), post, pauses

    def test_it_posts_json_lines_with_the_bearer_token_and_the_stream_fields_and_needs_no_ssh(self):
        store, post, _ = self.store()
        noted = A.InMemoryShippedKeys()
        out = A.ship(self.EVENTS, store, noted)
        self.assertEqual(out, {"shipped": 3, "pending": 0})
        url, body, headers = post.requests[0]
        self.assertEqual(url, "https://logs.kinowo.net/insert/jsonline?_stream_fields=source,record&_time_field=_time&_msg_field=_msg")
        self.assertEqual(headers["Authorization"], "Bearer tok-123")
        self.assertEqual([json.loads(x)["key"] for x in body.decode().splitlines()], ["k0", "k1", "k2"])
        self.assertEqual(noted.read(), {"k0", "k1", "k2"})

    def test_a_401_keeps_the_backlog_notes_the_reason_and_is_not_retried(self):
        store, post, pauses = self.store(401)
        noted, lag = A.InMemoryShippedKeys(), A.InMemoryShipLag()
        out = A.ship(self.EVENTS, store, noted, lag=lag, now=5.0)
        self.assertEqual(out, {"shipped": 0, "pending": 3})
        self.assertEqual((len(post.requests), pauses, noted.read()), (1, [], set()))
        self.assertIn("token refused", lag.read()["reason"])

    def test_a_5xx_is_retried_after_a_pause_and_then_stored(self):
        store, post, pauses = self.store(503, 502, 200)
        out = A.ship(self.EVENTS, store, A.InMemoryShippedKeys())
        self.assertEqual((out, len(post.requests), pauses), ({"shipped": 3, "pending": 0}, 3, [2.0, 4.0]))

    def test_an_outage_that_outlasts_the_retries_keeps_the_backlog(self):
        store, post, _ = self.store(500, OSError("unreachable: timed out"), 504)
        noted, lag = A.InMemoryShippedKeys(), A.InMemoryShipLag()
        out = A.ship(self.EVENTS, store, noted, lag=lag, now=5.0)
        self.assertEqual((out, len(post.requests), noted.read()), ({"shipped": 0, "pending": 3}, 3, set()))
        self.assertIn("post failed", lag.read()["reason"])
        out = A.ship(self.EVENTS, self.store()[0], noted)  # the next call posts what waited
        self.assertEqual(out, {"shipped": 3, "pending": 0})

    def test_a_failed_door_falls_back_to_a_live_ssh_master_and_a_redirect_is_never_a_store(self):
        store, post, _ = self.store(302, reads_up=True)
        reads = store.reads
        out = A.ship(self.EVENTS, store, A.InMemoryShippedKeys())
        self.assertEqual((out, len(post.requests), len(reads.lines)), ({"shipped": 3, "pending": 0}, 1, 3))

    def test_an_undeployed_route_keeps_the_backlog_and_notes_the_lag_while_it_answers_404_or_a_redirect(self):
        for status in (404, 302):
            store, post, _ = self.store(status, status, status)
            noted, lag = A.InMemoryShippedKeys(), A.InMemoryShipLag()
            out = A.ship(self.EVENTS, store, noted, lag=lag, now=5.0)
            self.assertEqual(out, {"shipped": 0, "pending": 3}, status)
            self.assertEqual(noted.read(), set(), status)
            self.assertTrue(lag.read()["reason"], status)

    def test_a_413_is_final_and_names_the_status(self):
        store, post, _ = self.store(413)
        with self.assertRaises(OSError) as cm:
            store.insert(self.EVENTS)
        self.assertIn("HTTP 413", str(cm.exception))
        self.assertEqual(len(post.requests), 1)

    def test_reads_stay_on_the_ssh_store(self):
        store, _, _ = self.store(reads_up=False)
        self.assertFalse(store.available())
        self.assertTrue(store.can_insert())

    def test_the_token_comes_from_the_environment_first_then_the_vault_and_never_from_nowhere(self):
        self.assertEqual(A.vl_token(" env-tok\n", lambda: "vault"), "env-tok")
        self.assertEqual(A.vl_token("", lambda: "vault\n"), "vault")
        self.assertIsNone(A.vl_token("", lambda: None))
        self.assertIsNone(A.vl_token("", lambda: ""))

    def test_the_keychain_sits_between_the_environment_and_the_vault(self):
        self.assertEqual(A.vl_token("", lambda: "keychain\n", lambda: "vault"), "keychain")
        self.assertEqual(A.vl_token("env", lambda: "keychain", lambda: "vault"), "env")
        self.assertEqual(A.vl_token("", lambda: None, lambda: "vault"), "vault")

    def test_the_keychain_reader_asks_security_for_the_item_and_never_puts_a_value_in_argv(self):
        calls = []

        def run(args, timeout=60):
            calls.append(list(args))
            return subprocess.CompletedProcess(args, 0, "tok\n", "")
        self.assertEqual(A.keychain_vl_token(run, "darwin"), "tok")
        self.assertEqual(calls, [["security", "find-generic-password", "-s", "agentctl-vl-token", "-a", "agentctl", "-w"]])

    def test_the_keychain_reader_is_silent_off_macos_and_when_the_item_is_absent(self):
        def absent(args, timeout=60):
            return subprocess.CompletedProcess(args, 44, "", "could not be found")

        def never(args, timeout=60):
            raise AssertionError("no keychain off macOS")
        self.assertIsNone(A.keychain_vl_token(absent, "darwin"))
        self.assertIsNone(A.keychain_vl_token(never, "linux"))

    def test_a_deferred_store_looks_up_its_token_only_on_first_use_and_once(self):
        built = []
        store = A.DeferredLogStore(lambda: built.append(1) or SimpleNamespace(can_insert=lambda: True))
        self.assertEqual(built, [])
        self.assertTrue(store.can_insert())
        self.assertTrue(store.can_insert())
        self.assertEqual(built, [1])

    def test_a_replay_with_no_note_and_no_ssh_posts_instead_of_waiting(self):
        store, post, _ = self.store(reads_up=False)
        out = A.ship(self.EVENTS, store, A.InMemoryShippedKeys())
        self.assertEqual(out["shipped"], 3)


class SshStoreTest(unittest.TestCase):
    def store(self, rc=0, out=""):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            return subprocess.CompletedProcess(argv, rc, out, "boom")
        return A.SshLogStore(run), calls

    def test_it_is_available_only_while_an_ssh_master_is_up_and_never_authenticates_afresh(self):
        store, calls = self.store(rc=255)
        self.assertFalse(store.available())
        self.assertEqual(calls[0][0], ["ssh", "-O", "check", "monitoring-1"])

    def test_insert_posts_json_lines_on_stdin_through_curl_and_raises_on_a_refusal(self):
        store, calls = self.store()
        store.insert([{"key": "a", "_time": "2026-12-03T10:00:00Z"}])
        argv, kw = calls[0]
        self.assertIn("BatchMode=yes", argv)
        self.assertIn("/insert/jsonline?_stream_fields=source,record", argv[-1])
        self.assertEqual(json.loads(kw["input"])["key"], "a")
        with self.assertRaises(OSError):
            self.store(rc=22)[0].insert([{"key": "a"}])

    def test_events_query_names_the_records_and_parses_the_rows(self):
        store, calls = self.store(out='{"key":"a","start":"1"}\n')
        self.assertEqual(store.events(("agentctl.check", "agentctl.drift_red"), 100.0), [{"key": "a", "start": "1"}])
        self.assertIn("query=source:agentctl record:(agentctl.check OR agentctl.drift_red)", calls[0][0][-1] + " ".join(calls[0][0]))


if __name__ == "__main__":
    unittest.main()


MARKED = """2026-12-06T10:00:00.0000000Z ▸ pre-push a — for 3 changed path(s)
2026-12-06T10:00:00.1000000Z ▸ pre-push STEP a START 1000.5
2026-12-06T10:00:10.0000000Z ▸ pre-push a ok (10s)
2026-12-06T10:00:10.1000000Z ▸ pre-push STEP a END 1010.5 ok
2026-12-06T10:00:10.2000000Z ▸ pre-push STEP b START 1012.0
2026-12-06T10:00:40.0000000Z ! pre-push b FAILED (28s)
2026-12-06T10:00:40.1000000Z ▸ pre-push STEP b END 1040.0 FAILED
"""


class StepMarkersTest(unittest.TestCase):
    """THE STEP MARKERS (the owner, 2026-12-03, STATS QUALITY (b)): the hook prints `STEP <step> START <epoch>` and
    `STEP <step> END <epoch> <ok|FAILED|STALLED>`, so a step's time is read from the log, never estimated."""

    def test_a_step_is_read_with_its_own_start_and_end(self):
        self.assertEqual(A.hook_step_times(MARKED), {"a": (1000.5, 1010.5), "b": (1012.0, 1040.0)})
        self.assertEqual(A.hook_step_times(LOG), {}, "a log of the old hook has no markers")

    def test_a_step_with_no_end_marker_is_not_timed(self):
        self.assertEqual(A.hook_step_times("▸ pre-push STEP a START 5.0\n"), {})

    def test_records_sit_at_their_marked_times_and_fall_back_to_back_without_them(self):
        parent = {"key": "gh:1:1:9", "start": 900.0, "end": 2000.0, "outcome": "red_test"}
        steps = A.hook_steps(MARKED)
        marked = A.hook_step_records(parent, steps, A.hook_step_times(MARKED))
        self.assertEqual([(r["check"], r["start"], r["end"], r["duration_s"]) for r in marked],
                         [("a", 1000.5, 1010.5, 10.0), ("b", 1012.0, 1040.0, 28.0)])
        plain = A.hook_step_records(parent, steps)
        self.assertEqual([(r["start"], r["end"]) for r in plain], [(900.0, 910.0), (910.0, 938.0)])

    def test_a_passing_landing_job_gives_its_steps_too_and_the_two_budgets_are_apart(self):
        src = source()
        src._logs[110] = MARKED.replace("FAILED", "ok").replace("! pre-push", "▸ pre-push")
        log = A.InMemoryCheckLog()
        A.check_sync(src, log, 0.0, lambda s: None, workflows=("precommit-check.yml",), log_budget=0)
        by = {r["key"]: r for r in log.read()}
        self.assertEqual((by["step:gh:11:1:110:a"]["outcome"], by["step:gh:11:1:110:a"]["start"]), ("pass", 1000.5))
        self.assertNotIn("step:gh:12:1:120:itrest", by, "the failed jobs' budget was 0")
        src2, log2 = source(), A.InMemoryCheckLog()
        A.check_sync(src2, log2, 0.0, lambda s: None, workflows=("precommit-check.yml",), step_log_budget=0)
        self.assertNotIn("log 110", src2.calls, "a passing job's log is read only within its own budget")


class TreeLookupTest(unittest.TestCase):
    def test_a_commits_tree_is_asked_once_and_a_commit_gone_is_remembered_as_gone(self):
        asked, cache = [], A.InMemoryTreeCache()
        look = A.TreeLookup(lambda sha: asked.append(sha) or {"a": "T"}.get(sha), cache, budget=5)
        self.assertEqual((look("a"), look("a"), look("zz"), look("zz")), ("T", "T", A.TREE_GONE, A.TREE_GONE))
        self.assertEqual(asked, ["a", "zz"])

    def test_past_its_budget_a_lookup_says_unknown_and_remembers_nothing(self):
        cache = A.InMemoryTreeCache()
        look = A.TreeLookup(lambda sha: "T", cache, budget=1)
        self.assertEqual((look("a"), look("b")), ("T", None))
        self.assertEqual(cache.get("b"), None)

    def test_a_failed_ask_is_unknown_not_gone_and_is_asked_again_next_pass(self):
        cache, attempts = A.InMemoryTreeCache(), []

        def fetch(sha):
            attempts.append(sha)
            if len(attempts) == 1:
                raise A.ForgeHTTPError("gh api GET git/commits/a: HTTP 502")
            return "T"
        look = A.TreeLookup(fetch, cache, budget=5)
        self.assertEqual((look("a"), cache.get("a")), (None, None))
        self.assertEqual(look("a"), "T")

    def test_only_a_404_or_422_says_the_commit_is_gone(self):
        src = A.GhCheckRunSource(lambda s: None)
        for status, want in (("404", None), ("422", None)):
            with mock.patch.object(A, "api", side_effect=A.ForgeHTTPError(f"gh api GET git/commits/a: gh: Not Found (HTTP {status})")):
                self.assertIs(src.commit_tree("o/r", "a"), want)
        for status in ("403", "502"):
            with mock.patch.object(A, "api", side_effect=A.ForgeHTTPError(f"gh: API rate limit exceeded (HTTP {status})")):
                with self.assertRaises(A.ForgeHTTPError):
                    src.commit_tree("o/r", "a")

    def test_the_file_cache_keeps_trees_between_runs(self):
        p = os.path.join(tempfile.mkdtemp(), "trees.json")
        A.FileTreeCache(p).put("a", "T")
        self.assertEqual(A.FileTreeCache(p).get("a"), "T")
        self.assertIsNone(A.FileTreeCache(p).get("b"))


class IdenticalTreeFlakeTest(unittest.TestCase):
    """STATS QUALITY (a): a red that a pass on another commit with the SAME TREE answers is a flake (red then green with no
    code change), recorded as `cleared` with `cleared_by: tree`; before, its compare diff read as a bookkeeping fix."""

    def by_check(self, trees):
        return {f["check"]: f for f in A.followup_records(HISTORY, NOW, paths, trees)}

    def test_a_pass_on_another_sha_with_the_same_tree_clears_the_refusal(self):
        got = self.by_check(trees_of(s1="T", s3="T"))
        self.assertEqual((got["nosync"]["outcome"], got["nosync"]["cleared_by"], got["nosync"]["key"]),
                         ("cleared", "tree", "followup2:b1:tree"))
        self.assertEqual((got["jsquality"]["outcome"], got["jsquality"]["cleared_by"]), ("cleared", "sha"))
        self.assertEqual((got["sbt"]["outcome"], got["sbt"]["cleared_by"]), ("fix_code", None), "s1 and s2 differ")

    def test_trees_not_yet_known_keep_the_refusal_waiting(self):
        got = self.by_check(lambda sha: None)
        self.assertNotIn("nosync", got)
        self.assertNotIn("sbt", got)
        self.assertEqual(got["jsquality"]["outcome"], "cleared", "same sha needs no tree")

    def test_a_commit_gone_from_github_leaves_the_diff_to_decide(self):
        got = self.by_check(lambda sha: A.TREE_GONE)
        self.assertEqual((got["nosync"]["outcome"], got["sbt"]["outcome"]), ("fix_bookkeeping", "fix_code"))

    def test_an_old_followup_is_superseded_by_its_tree_record_in_the_verdict(self):
        old = [f for f in A.followup_records(HISTORY, NOW, paths, NO_TREES) if f["check"] == "nosync"]
        self.assertEqual(old[0]["outcome"], "fix_bookkeeping")
        log = A.InMemoryCheckLog()
        log.append(HISTORY + old)
        new = A.followup_sync(log, NOW, paths, trees_of(s1="T", s3="T"))
        self.assertEqual([f["key"] for f in new if f["check"] == "nosync"], ["followup2:b1:tree"], "the backfill of the old one")
        row = {r["check"]: r for r in A.verdict(log.read(), 0.0, NOW)["rows"]}["hook:nosync"]
        self.assertEqual((row["refusals"], row["cleared"], row["fix_bookkeeping"], row["flake_tree"]), (1, 1, 0, 1))

    def test_a_legacy_followup_is_ignored_and_derived_afresh(self):
        legacy = [{**f, "key": str(f["key"]).replace("followup2:", "followup:")}
                  for f in A.followup_records(HISTORY, NOW, paths, NO_TREES) if f["check"] == "jsquality"]
        log = A.InMemoryCheckLog()
        log.append(HISTORY + legacy)
        self.assertEqual([f["key"] for f in A.followup_sync(log, NOW, paths, NO_TREES) if f["check"] == "jsquality"], ["followup2:c1"])
        self.assertEqual({r["check"]: r for r in A.verdict(log.read(), 0.0, NOW)["rows"]}["hook:jsquality"]["refusals"], 1)

    def test_the_tree_flake_is_counted_per_check_and_said(self):
        recs = HISTORY + A.followup_records(HISTORY, NOW, paths, trees_of(s1="T", s3="T"))
        rep = A.verdict(recs, 0.0, NOW)
        row = {r["check"]: r for r in rep["rows"]}
        self.assertEqual((row["hook:nosync"]["flake_tree"], row["hook:jsquality"]["flake_tree"]), (1, 0))
        self.assertIn("tree-flakes", A.render_verdict(rep))
        line = A.check_event(next(r for r in recs if r.get("cleared_by") == "tree"))
        self.assertEqual((line["record"], line["cleared_by"]), ("agentctl.check_followup", "tree"))


def main_job(key, check, outcome, start, sha, workflow="main.yml"):
    return {"key": key, "check": check, "outcome": outcome, "start": start, "end": start + 600, "sha": sha, "id": "main",
            "branch": "main", "workflow": workflow, "scope": "main", "level": "job", "source": "gh", "duration_s": 600.0,
            "queue_s": 10.0, "run_id": int(key[-1:] or 0), "attempt": 1}


MAIN_HISTORY = [main_job("m1", "ci / e2e (corpus)", "red_ratchet", 1000.0, "sha-a"),
                main_job("m2", "ci / e2e (corpus)", "pass", 5000.0, "sha-b"),
                main_job("m3", "ci / commit rules", "red_test", 2000.0, "sha-a"),
                main_job("m4", "ci / commit rules", "pass", 2500.0, "sha-a"),
                main_job("m5", "ci / test (rest)", "red_test", 3000.0, "sha-c"),
                main_job("m6", "ci / scope", "red_test", 3000.0, "sha-c")]
MOVED_AT = 1796256000.0 + 1000.0  # after 2026-12-03


class EscapeTest(unittest.TestCase):
    """STATS QUALITY (c): a red of Main that a landing check runs too, traced to the check, fixed on a later commit."""

    def test_a_main_red_fixed_on_a_later_sha_is_an_escape_of_each_check_that_runs_the_job(self):
        got = A.escape_records(MAIN_HISTORY)
        by = {(e["ckey"], e["check"]): e for e in got}
        e = by[("hook:eslint", "ci / e2e (corpus)")]
        self.assertEqual((e["source"], e["sha"], e["fix_sha"], e["fixed_after_s"], e["key"]),
                         ("escape", "sha-a", "sha-b", 5600.0 - 1600.0, "escape:m1:hook:eslint"))
        self.assertEqual(e["outcome"], "missed", "a record from before the check moved: the landing check ran and let it through")

    def test_a_red_cleared_on_the_same_sha_is_a_flake_and_an_open_or_unmapped_red_is_no_escape(self):
        got = A.escape_records(MAIN_HISTORY)
        self.assertEqual([e for e in got if e["check"] == "ci / commit rules"], [], "m4 passed on the same sha")
        self.assertEqual([e for e in got if e["check"] == "ci / test (rest)"], [], "no later pass yet: waits")
        self.assertEqual([e for e in got if e["check"] == "ci / scope"], [], "no landing check runs the scope job")

    def test_a_red_after_the_check_moved_to_main_is_a_moved_escape(self):
        late = [main_job("m7", "ci / test (heavy1)", "red_ratchet", MOVED_AT, "sha-d"),
                main_job("m8", "ci / test (heavy1)", "pass", MOVED_AT + 4000, "sha-e")]
        e = {x["ckey"]: x for x in A.escape_records(late)}
        self.assertEqual(e["hook:snapshot"]["outcome"], "moved")
        back = [main_job("m9", "ci / e2e (corpus)", "red_ratchet", MOVED_AT, "sha-f"),
                main_job("m10", "ci / e2e (corpus)", "pass", MOVED_AT + 4000, "sha-g")]
        self.assertEqual({x["ckey"]: x for x in A.escape_records(back)}["hook:eslint"]["outcome"], "missed")

    def test_escapes_are_recorded_once_and_counted_per_check_in_the_verdict_without_being_checks(self):
        log = A.InMemoryCheckLog()
        log.append(HISTORY + MAIN_HISTORY)
        n = len(A.escape_sync(log))
        self.assertGreater(n, 0)
        self.assertEqual(A.escape_sync(log), [])
        self.assertNotIn("main/e2e", " ".join(A.check_report(log.read())["checks"]))
        rep = A.verdict(log.read(), 0.0, NOW)
        row = {r["check"]: r for r in rep["rows"]}
        self.assertEqual((row["hook:eslint"]["escapes"], row["hook:eslint"]["escapes_moved"], row["hook:eslint"]["escape_fix_p50_s"]),
                         (1, 0, 4000.0))
        self.assertEqual(A.check_event(next(r for r in log.read() if r.get("source") == "escape"))["record"], "agentctl.check_escape")

    def test_every_mapped_check_has_a_coverage_row_that_runs_on_main(self):
        for key in A.MAIN_JOBS:
            self.assertTrue(A.CHECK_COVERAGE[key].startswith("main:"), key)


class DerivedSyncTest(unittest.TestCase):
    def test_one_sync_records_the_tree_cleared_refusals_and_the_escapes_and_a_second_adds_nothing(self):
        log = A.InMemoryCheckLog()
        log.append(HISTORY + MAIN_HISTORY)
        src = A.InMemoryCheckRunSource({}, {}, trees={"s1": "T", "s3": "T"})
        cache = A.InMemoryTreeCache()
        A.derived_sync(log, src, NOW, lambda s: None, cache)
        keys = log.keys()
        self.assertIn("followup2:b1:tree", keys)
        self.assertIn("escape:m1:hook:eslint", keys)
        n = len(keys)
        asked = [c for c in src.calls if c.startswith("tree")]
        A.derived_sync(log, src, NOW, lambda s: None, cache)
        self.assertEqual((len(log.keys()), [c for c in src.calls if c.startswith("tree")]), (n, asked), "the trees are cached, the records keyed")
