"""The pure decisions split out of mixed functions (ac-mixed-3, 2026-12-22): each runs on plain values, no fake."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class ForgePureTest(unittest.TestCase):
    def test_workflow_runs_of_reads_a_page_and_tolerates_none(self):
        self.assertEqual(A.workflow_runs_of({"workflow_runs": [{"id": 1}]}), [{"id": 1}])
        self.assertEqual(A.workflow_runs_of(None), [])
        self.assertEqual(A.workflow_runs_of({"workflow_runs": None}), [])
        self.assertEqual(A.workflow_runs_of({}), [])

    def test_workflow_name_index_maps_id_and_path_and_skips_nameless(self):
        answer = {"workflows": [{"id": 7, "path": ".github/a.yml", "name": "A"}, {"id": 8, "path": "b.yml"}]}
        self.assertEqual(A._workflow_name_index(answer), {7: "A", ".github/a.yml": "A"})
        self.assertEqual(A._workflow_name_index(None), {})

    def test_run_list_failure_names_a_missing_workflow_file_only_for_a_workflow_listing(self):
        e = A.ForgeHTTPError("HTTP 404 Not Found")
        with_workflow = A._run_list_failure(e, "o/r", "actions/workflows/x.yml/runs", {"workflow": "x.yml"})
        self.assertIn("workflow x.yml not found on the default branch", str(with_workflow))
        self.assertIn("repos/o/r/actions/workflows/x.yml/runs", str(with_workflow))
        without = A._run_list_failure(e, "o/r", "actions/runs", {})
        self.assertEqual(str(without), "gh run list: HTTP 404 Not Found")
        other = A._run_list_failure(A.ForgeHTTPError("HTTP 500"), "o/r", "p", {"workflow": "x.yml"})
        self.assertEqual(str(other), "gh run list: HTTP 500")

    def test_run_list_request_quotes_the_workflow_and_keeps_branch_and_status(self):
        self.assertEqual(A._run_list_request({"workflow": "a b.yml", "branch": "main", "limit": 5}),
                         ("actions/workflows/a%20b.yml/runs", {"exclude_pull_requests": "true", "branch": "main"}))
        self.assertEqual(A._run_list_request({"status": "queued"}),
                         ("actions/runs", {"exclude_pull_requests": "true", "status": "queued"}))

    def test_runs_listed_is_complete_on_a_short_page_within_the_limit(self):
        raw = [{"id": i, "run_number": i} for i in (3, 2, 1)]
        got = A._runs_listed(raw, per=5, run_number=None, limit=2)
        self.assertEqual([r["id"] for r in got], [3, 2])
        self.assertFalse(got.complete)  # three matched, two kept
        self.assertTrue(A._runs_listed(raw, per=5, run_number=None, limit=3).complete)
        self.assertFalse(A._runs_listed(raw, per=3, run_number=None, limit=9).complete)  # a full page: more may follow

    def test_runs_listed_matches_a_run_number_among_the_page(self):
        raw = [{"id": 10, "run_number": 4}, {"id": 11, "run_number": 5}]
        got = A._runs_listed(raw, per=100, run_number="5", limit=5)
        self.assertEqual([r["id"] for r in got], [11])
        self.assertTrue(got.complete)

    def test_runs_at_tip_takes_the_branch_as_a_name_or_a_ref(self):
        runs = [{"id": 1, "head_sha": "s", "head_branch": "b"}, {"id": 2, "head_sha": "s", "head_branch": "refs/heads/b"},
                {"id": 3, "head_sha": "t", "head_branch": "b"}, {"id": 4, "head_sha": "s", "head_branch": "c"}]
        self.assertEqual([r["id"] for r in A.runs_at_tip(runs, "b", "s")], [1, 2])
        self.assertEqual(A.runs_at_tip([], "b", "s"), [])

    def test_newest_run_is_the_highest_id_and_none_for_none(self):
        self.assertEqual(A.newest_run([{"id": 2}, {"id": "9"}, {"id": 4}, {}]), {"id": "9"})
        self.assertIsNone(A.newest_run([]))

    def test_fresh_runner_queue_is_stamped_within_the_age_or_none(self):
        q = {"ok": 1000, "running": {}}
        self.assertIs(A.fresh_runner_queue(q, 1000 + A.RUNNERS_PAGE_MAX_AGE), q)
        self.assertIsNone(A.fresh_runner_queue(q, 1000 + A.RUNNERS_PAGE_MAX_AGE + 1))
        for bad in (None, {}, {"ok": "x"}, {"ok": None}):  # a missing page record reads None
            self.assertIsNone(A.fresh_runner_queue(bad, 1000))

    def test_runners_page_path_is_the_configured_file_else_the_pages_cache(self):
        self.assertEqual(A.runners_page_path("/x/y.json"), "/x/y.json")
        self.assertTrue(A.runners_page_path(None).endswith(".cache/ci-runners-page/last-good.json"))
        self.assertTrue(A.runners_page_path("").endswith("last-good.json"))

    def test_index_past_needs_a_run_updated_at_or_after_the_creation(self):
        runs = [{"updated_at": "2026-12-01T10:00:00Z"}]
        created = A.iso_epoch("2026-12-01T10:00:00Z")
        self.assertTrue(A.index_past(created, runs))
        self.assertFalse(A.index_past(created + 1, runs))
        self.assertFalse(A.index_past(created, []))
        self.assertFalse(A.index_past(created, [{"updated_at": None}]))

    def test_run_id_numbered_is_the_first_match_by_number_as_text(self):
        runs = [{"run_number": 3, "id": 30}, {"run_number": 4, "id": 40}, {"run_number": 4, "id": 41}]
        self.assertEqual(A.run_id_numbered(runs, "4"), 40)
        self.assertIsNone(A.run_id_numbered(runs, 9))


class CheckPollPureTest(unittest.TestCase):
    def test_jobs_of_reads_a_jobs_page_and_tolerates_none(self):
        self.assertEqual(A.jobs_of({"jobs": [{"name": "a"}]}), [{"name": "a"}])
        self.assertEqual(A.jobs_of(None), [])
        self.assertEqual(A.jobs_of({"jobs": None}), [])

    def test_names_run_and_names_open_run_compare_ids_as_text(self):
        runs = [{"id": 5, "status": "completed"}, {"id": 6, "status": "queued"}]
        self.assertTrue(A.names_run(runs, "5"))
        self.assertFalse(A.names_run(runs, 7))
        self.assertTrue(A.names_open_run(runs, 6))
        self.assertFalse(A.names_open_run(runs, 5))  # completed

    def test_verdict_jobs_unread_until_both_are_on_the_record(self):
        self.assertTrue(A.verdict_jobs_unread({}))
        self.assertTrue(A.verdict_jobs_unread({"verdict_jobs": [], "verdict_expect": None}))
        self.assertFalse(A.verdict_jobs_unread({"verdict_jobs": [], "verdict_expect": []}))

    def test_jobs_decision_is_none_without_verdict_jobs_or_a_verdict(self):
        jobs = [{"name": "check", "status": "completed", "conclusion": "success"}]
        self.assertIsNone(A.jobs_decision({"verdict_jobs": [], "verdict_expect": []}, jobs))
        self.assertIsNone(A.jobs_decision({"verdict_jobs": ["check"], "verdict_expect": []}, [{"name": "check", "status": "queued"}]))
        verdict, failed, going = A.jobs_decision({"verdict_jobs": ["check"], "verdict_expect": []}, jobs)
        self.assertEqual((verdict, failed, going), ("success", [], []))
        verdict, failed, _ = A.jobs_decision({"verdict_jobs": ["check"], "verdict_expect": []},
                                             [{"name": "x", "status": "completed", "conclusion": "failure"}])
        self.assertEqual((verdict, [j["name"] for j in failed]), ("failure", ["x"]))

    def test_jobs_out_names_the_verdict_jobs_and_what_was_not_waited_for(self):
        self.assertEqual(A.jobs_out("N", "success", "u", ["a", "b"], [], []), "N: success (its verdict jobs: a, b)")
        self.assertEqual(A.jobs_out("N", "success", "u", ["a"], [{"name": "slow"}, {}], []),
                         "N: success (its verdict jobs: a; not waited for: slow, ?)")
        self.assertEqual(A.jobs_out("N", "failure", "http://u", ["a"], [], [["-- x", "l1"], ["-- y"]]),
                         "N failed: http://u\n-- x\nl1\n-- y")

    def test_unlogged_failed_jobs_are_the_failed_ones_with_no_log_lines(self):
        jobs = [{"name": "a", "conclusion": "failure"}, {"name": "b", "conclusion": "failure"},
                {"name": "c", "conclusion": "success"}]
        self.assertEqual([j["name"] for j in A.unlogged_failed_jobs(jobs, {"a": ["l"]})], ["b"])
        self.assertEqual(A.unlogged_failed_jobs([], {}), [])

    def test_failed_run_out_lists_logs_then_the_unreadable_note_then_lost_runners(self):
        self.assertEqual(A.failed_run_out("N", "u", {"j": ["l1", "l2"]}, "", ["lost"]), "N failed: u\n-- j\nl1\nl2\nlost")
        self.assertEqual(A.failed_run_out("N", "u", {}, "(its failed log could not be read: x)", []),
                         "N failed: u\n(its failed log could not be read: x)")

    def test_finished_run_out_is_success_or_the_status(self):
        self.assertEqual(A.finished_run_out("N", 5, "success"), "N: success")
        self.assertEqual(A.finished_run_out("N", 5, "cancelled"), f"{A.REMOTE_WORKFLOW} run 5 cancelled")


class StatsPureTest(unittest.TestCase):
    def test_stats_destination_prefers_the_configured_url_off_disables(self):
        self.assertEqual(A.stats_destination("http://x/", "laptop"), "http://x")
        self.assertIsNone(A.stats_destination("off", "server"))
        self.assertEqual(A.stats_destination(None, "server"), A.STATS_URL_SERVER)
        self.assertIsNone(A.stats_destination("", "laptop"))

    def test_logsql_form_carries_the_window_only_when_given(self):
        self.assertEqual(A.logsql_form("q", None, None, 7), b"query=q&limit=7")
        body = A.logsql_form("q w", 0, 3600, 7).decode()
        self.assertIn("start=1970-01-01T00%3A00%3A00", body)
        self.assertIn("end=1970-01-01T01%3A00%3A00", body)

    def test_logsql_rows_reads_one_object_per_nonblank_line(self):
        self.assertEqual(A.logsql_rows('{"a": 1}\n\n  \n{"b": 2}\n'), [{"a": 1}, {"b": 2}])
        self.assertEqual(A.logsql_rows(""), [])

    def test_diffable_range_needs_clone_base_and_tip(self):
        self.assertEqual(A.diffable_range("/r", {"base": "b", "tip": "t"}, {}), ("b", "t"))
        self.assertIsNone(A.diffable_range(None, {"base": "b", "tip": "t"}, {}))
        self.assertIsNone(A.diffable_range("/r", {"base": "b"}, {}))
        self.assertEqual(A.diffable_range("/r", {}, {"base": "b", "landed_sha": "L"}), ("b", "L"))

    def test_diff_names_lists_files_on_exit_zero_only(self):
        self.assertEqual(A.diff_names(0, "a\n\nb/c\n"), ["a", "b/c"])
        self.assertIsNone(A.diff_names(128, "a\n"))

    def test_check_runs_from_joins_run_rows_and_their_job_rows(self):
        rows = [{"kind": "job", "run_id": 1, "job": "x"}, {"kind": "run", "run_id": 1, "wall_s": 5, "start": "10"},
                {"kind": "run", "run_id": 2, "wall_s": 6}]
        got = A.check_runs_from(rows)
        self.assertEqual([r["run_id"] for r in got], [1, 2])
        self.assertEqual(got[0]["jobs"], [{"kind": "job", "run_id": 1, "job": "x"}])
        self.assertEqual((got[0]["wall_s"], got[0]["start"]), (5, 10.0))
        self.assertEqual(A.check_runs_from([]), [])

    def test_jobs_of_attempt_matches_the_runs_attempt_first_by_default(self):
        jobs = [{"id": 1}, {"id": 2, "run_attempt": 2}, {"id": 3, "run_attempt": "1"}]
        self.assertEqual([j["id"] for j in A.jobs_of_attempt(jobs, {})], [1, 3])
        self.assertEqual([j["id"] for j in A.jobs_of_attempt(jobs, {"run_attempt": 2})], [2])

    def test_gate_rows_names_each_by_its_gate_workflow_oldest_first(self):
        repo = A.STATS_GATE_REPO
        rows = [{"repo": repo, "workflow_file": "m.yml", "workflow": "Main (run 2)", "end": "20"},
                {"repo": repo, "workflow_file": "m.yml", "workflow": "Main (run 1)", "end": "10"},
                {"repo": repo, "workflow_file": "other.yml", "end": "5"},
                {"repo": "x/y", "workflow_file": "m.yml", "end": "1"}]
        got = A.gate_rows(rows, {"m.yml": "Main"})
        self.assertEqual([(r["workflow"], r["run_name"]) for r in got], [("Main", "Main (run 1)"), ("Main", "Main (run 2)")])


class StoreTokenPureTest(unittest.TestCase):
    def test_vault_refusal_says_why_secrets_is_not_tried(self):
        self.assertIn("not an interactive foreground run", A.vault_refusal(False, "/s", "w"))
        self.assertTrue(A.vault_refusal(False, "/s", "w").startswith("w; "))
        self.assertEqual(A.vault_refusal(True, None, "w"), "w; no `secrets` command found")
        self.assertIsNone(A.vault_refusal(True, "/s", "w"))

    def test_vault_answer_takes_the_token_on_exit_zero(self):
        self.assertEqual(A.vault_answer(0, "tok\n", "w", "ns"), ("tok", "w"))

    def test_vault_answer_without_a_token_says_the_vault_is_locked(self):
        tok, why = A.vault_answer(1, "", "w", "ns")
        self.assertEqual(tok, "")
        self.assertEqual(why, "w; the vault is locked for this process (its session ended, or `! secrets unlock ns`)")
        tok, why = A.vault_answer(0, "  \n", "w", "ns")  # exit 0 and nothing printed
        self.assertEqual(tok, "")
        self.assertIn("locked", why)

    def test_vault_answer_names_a_prompt_nobody_answered_on_124(self):
        tok, why = A.vault_answer(124, "", "w", "ns")
        self.assertEqual(tok, "")
        self.assertIn("did not answer in 120 s", why)
        self.assertTrue(why.endswith("`! secrets unlock ns`)"))

    def test_secrets_runnable_needs_both_the_foreground_and_the_command(self):
        self.assertTrue(A.secrets_runnable(True, "/s"))
        self.assertFalse(A.secrets_runnable(True, None))
        self.assertFalse(A.secrets_runnable(False, "/s"))

    def test_vault_vl_answer_is_stdout_on_exit_zero_else_none(self):
        self.assertEqual(A.vault_vl_answer(0, "t"), "t")
        self.assertIsNone(A.vault_vl_answer(1, "t"))


if __name__ == "__main__":
    unittest.main()
