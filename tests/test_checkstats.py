"""Check statistics (checkrecord / checklog / checksync / checkview / checkcmd): the record of a check run, the append-only
log behind a port, the sync from GitHub's runs and jobs (a fake with GitHub's shapes), the precheck logs as records, and the
view's per-check numbers: a retry, a flake, a real refusal."""
import argparse, io, os, sys, tempfile, unittest
from contextlib import redirect_stdout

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

    def test_the_precheck_log_gives_each_step_and_which_one_refused(self):
        recs = A.precheck_records("e1", PRECHECK_FAIL, 1000.0, "sync", "f" * 40)
        self.assertEqual([(r["check"], r["outcome"], r["duration_s"]) for r in recs],
                         [("rebase", "pass", 0.0), ("rules", "pass", 1.0), ("lints", "red_test", 40.0)])
        self.assertEqual((recs[-1]["end"], recs[-1]["refused"]), (1000.0, "lints"))
        self.assertEqual(A.precheck_records("e2", PRECHECK_RATCHET, 1.0, "sync")[-1]["outcome"], "red_ratchet")
        unchecked = A.precheck_records("e3", "precheck rebase PASS (0 s)\nPRECHECK UNCHECKED: lints (21 s)\n", 5.0, "sync")
        self.assertEqual(unchecked[-1]["outcome"], "infra")


    def test_a_batch_drift_check_is_a_record_beside_the_others(self):
        outs = [{"tip": "t1", "verdict": "red", "secs": 3000, "at": 10000.0, "line": "takes-drift red"},
                {"tip": "t1", "verdict": "clean", "secs": 2900, "at": 20000.0, "line": ""},
                {"tip": "t2", "verdict": "none", "secs": 100, "at": 30000.0, "line": ""}]
        recs = A.drift_records("batch-1", outs)
        self.assertEqual([(r["outcome"], r["duration_s"], r["start"]) for r in recs],
                         [("red_test", 3000.0, 7000.0), ("pass", 2900.0, 17100.0), ("infra", 100.0, 29900.0)])
        self.assertEqual(A.retried_and_flakes(recs)[1], {"drift:batch-1:t1:10000.0"}, "red then clean on one tip: the drift lane's flake")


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
        self.sync(src, A.InMemoryCheckLog(), log_budget=1)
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


class CommandTest(unittest.TestCase):
    def test_analyze_syncs_then_reports_and_a_no_sync_run_only_reads(self):
        log = A.InMemoryCheckLog()
        d = tempfile.mkdtemp()
        put(os.path.join(d, "20261203-015110-movies-x-abc.log"), PRECHECK_FAIL)
        a = argparse.Namespace(since=0, backfill_days=0, no_sync=False, steps=False, json=False, tsv=True)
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


if __name__ == "__main__":
    unittest.main()
