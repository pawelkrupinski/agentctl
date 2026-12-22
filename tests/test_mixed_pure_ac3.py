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


class TreeReviewPureTest(unittest.TestCase):
    def test_busy_pids_are_the_cwds_at_or_inside_the_path(self):
        cwds = {1: "/w/a", 2: "/w/a/sub", 3: "/w/ab", 4: "/x"}
        self.assertEqual(A.busy_pids(cwds, "/w/a"), [1, 2])
        self.assertEqual(A.busy_pids({}, "/w/a"), [])

    def test_unclean_reason_reads_the_status_answer(self):
        self.assertIn("took over 30 s", A.unclean_reason(124, "", 30.0))
        self.assertEqual(A.unclean_reason(128, "", 30.0), "git status failed")
        self.assertEqual(A.unclean_reason(0, " M a\n?? b\n", 30.0), "dirty (2 changed/untracked)")
        self.assertIsNone(A.unclean_reason(0, " \n", 30.0))

    def test_keep_reason_gone_locked_busy_else_none(self):
        self.assertEqual(A.keep_reason(None, "/w", {}), "gone")
        self.assertEqual(A.keep_reason({"locked": ""}, "/w", {1: "/w"}), "locked")
        self.assertEqual(A.keep_reason({}, "/w", {9: "/w/z"}), "in use by pid [9]")
        self.assertIsNone(A.keep_reason({}, "/w", {9: "/elsewhere"}))

    def test_worktree_entry_is_the_one_naming_the_path(self):
        entries = [{"worktree": "/a"}, {"worktree": "/b", "x": 1}]
        self.assertEqual(A.worktree_entry(entries, "/b"), {"worktree": "/b", "x": 1})
        self.assertIsNone(A.worktree_entry(entries, "/c"))


class ParkPureTest(unittest.TestCase):
    def test_date_release_why_only_for_a_date_condition_that_passed(self):
        u = {"kind": "date", "at": "2026-12-01", "epoch": 100}
        self.assertEqual(A.date_release_why(u, 100), "its date 2026-12-01 passed")
        self.assertIsNone(A.date_release_why(u, 99))
        self.assertIsNone(A.date_release_why({"kind": "owner"}, 10**9))
        self.assertIsNone(A.date_release_why({"kind": "landed", "epoch": 0}, 10**9))
        self.assertEqual(A.date_release_why({"kind": "date", "at": "x"}, 0), "its date x passed")  # no epoch: time 0

    def test_orphans_without_drops_the_records_of_one_worktree(self):
        recs = {"a": {"worktree": "/w/one"}, "b": {"worktree": "/w/two"}, "c": None}
        keep, changed = A.orphans_without(recs, "/w/one")
        self.assertEqual((sorted(keep), changed), (["b", "c"], True))
        keep, changed = A.orphans_without(recs, "/w/none")
        self.assertEqual((sorted(keep), changed), (["a", "b", "c"], False))
        self.assertEqual(A.orphans_without(None, "/w/one"), ({}, False))

    def test_digest_line_waits_a_week_since_the_last_and_names_each_park(self):
        old = [("/w/a", {"at": 0, "reason": "r", "until": {}, "digest_at": 0})]
        self.assertIsNone(A.digest_line([], 10**9))
        self.assertIsNone(A.digest_line(old, A.PARK_DIGEST_EVERY - 1))
        line = A.digest_line(old, A.PARK_DIGEST_EVERY + 86400)
        self.assertEqual(line, "PARKED DIGEST: a (8 d, until the owner decides: r)")

    def test_stamp_digested_marks_every_park(self):
        old = [("a", {}), ("b", {"digest_at": 1})]
        A.stamp_digested(old, 9.0)
        self.assertEqual([m["digest_at"] for _w, m in old], [9.0, 9.0])

    def test_parked_summary_lists_only_parked_marks_sorted(self):
        marks = {"/w/b": {"state": "parked", "reason": "rb", "until": {}}, "/w/a": {"state": "released"},
                 "/w/c": {"state": "parked", "reason": "rc", "until": {"kind": "date", "at": "d"}}}
        self.assertEqual(A.parked_summary(marks), ["parked: 2", "  b  until the owner decides: rb", "  c  until d: rc"])
        self.assertEqual(A.parked_summary({}), ["parked: 0"])

    def test_repo_of_common_dir_is_the_parent_of_a_dot_git(self):
        self.assertEqual(A.repo_of_common_dir("/r/.git"), "/r")
        self.assertEqual(A.repo_of_common_dir("/r.git"), "/r.git")


class OrphanWorkPureTest(unittest.TestCase):
    def test_joined_last_words_keeps_the_last_n_nonblank_stripped_lines(self):
        self.assertEqual(A.joined_last_words([" a ", "", "b", "c", "d"], 3), "b | c | d")
        self.assertEqual(A.joined_last_words([], 3), "")
        self.assertEqual(len(A.joined_last_words(["x" * 500, "y" * 500], 3)), 600)

    def test_progress_verdict_at_work_until_idle_past_the_limit(self):
        self.assertEqual(A._progress_verdict(4, 100.0, 100.0), (True, "turn 4 at work"))
        ok, why = A._progress_verdict(4, 101.0, 100.0)
        self.assertFalse(ok)
        self.assertTrue(why.startswith("turn 4: no progress (transcript) for "))


class GovFitsPureTest(unittest.TestCase):
    def test_ramping_mem_counts_tickets_inside_the_ramp(self):
        tickets = [{"mem": 4, "at": 1000}, {"mem": 8, "at": 1000 - A.GOV_RAMP}, {"at": 999}, {"mem": 2}]
        self.assertEqual(A.ramping_mem(tickets, 1000), 4.0)  # a ticket with no `at` is from time 0: long grown
        self.assertEqual(A.ramping_mem([], 1000), 0.0)

    def test_queue_starved_on_the_run_queue_or_held_until_it_falls(self):
        over = A.RUNQ_STARVED * 10 + 1
        self.assertTrue(A.queue_starved((over, over), 10, "ok", 0.8))
        self.assertFalse(A.queue_starved(None, 10, "starved", 0.8))
        self.assertTrue(A.queue_starved((9, 1), 10, "starved", 0.8))  # still over LAPTOP_LOAD x cores
        self.assertFalse(A.queue_starved((7, 1), 10, "starved", 0.8))
        self.assertFalse(A.queue_starved((9, 1), 10, "ok", 0.8))

    def test_recorded_state_defaults_to_ok(self):
        self.assertEqual(A.recorded_state(None), "ok")
        self.assertEqual(A.recorded_state({"state": "starved"}), "starved")
        self.assertEqual(A.recorded_state({}), "ok")

    def test_checks_capped_at_the_cap(self):
        checks = [{"kind": "check"}, {"kind": "job"}]
        self.assertEqual(A.checks_capped(checks, 1), (False, "1/1 checks running (the check cap)", False))
        self.assertIsNone(A.checks_capped(checks, 2))


class ReposPureTest(unittest.TestCase):
    def test_usable_bin_repo_needs_a_checkout_and_no_dash(self):
        self.assertEqual(A.usable_bin_repo("/b", True), "/b")
        self.assertIsNone(A.usable_bin_repo("/b", False))
        self.assertIsNone(A.usable_bin_repo("-", True))

    def test_movies_clone_configured_else_by_the_host_role(self):
        self.assertEqual(A.movies_clone("/m", "server"), "/m")
        self.assertEqual(A.movies_clone(None, "server"), os.path.join(A.HOME, "movies"))
        self.assertEqual(A.movies_clone("", "laptop"), os.path.join(A.HOME, "projects", "movies"))

    def test_escalation_clones_name_bin_and_movies_only(self):
        self.assertEqual(set(A.ESCALATION_CLONES), {"bin", "movies"})
        self.assertIsNone(A.escalation_repo_path("infra"))

    def test_conf_of_repo_finds_the_watched_entry(self):
        confs = [{"repo": "o/a", "push": "land"}, {"repo": "o/b"}]
        self.assertEqual(A.conf_of_repo(confs, "o/b"), {"repo": "o/b"})
        self.assertIsNone(A.conf_of_repo(confs, "o/c"))
        self.assertIsNone(A.conf_of_repo([], "o/a"))


class RunOwnersPureTest(unittest.TestCase):
    def test_internal_path_by_tag_legacy_name_or_root(self):
        f = A.internal_path
        self.assertTrue(f("/x/y", True, "/c", "/q"))
        self.assertTrue(f("/x/movies-wt-check-12", False, "/c", "/q"))
        self.assertTrue(f("/x/movies-wt-waiting", False, "/c", "/q"))
        self.assertTrue(f("/c/tree", False, "/c/", "/q"))
        self.assertTrue(f("/q/tree", False, "/c", "/q/"))
        self.assertFalse(f("/c", False, "/c", "/q"))  # the root itself is no tree under it
        self.assertFalse(f("/x/movies-wt-check-x", False, "/c", "/q"))
        self.assertFalse(f("/x/y", False, "/c", "/q"))


class RedUntrackedPureTest(unittest.TestCase):
    def test_first_green_is_the_first_success_of_the_listing(self):
        runs = [{"conclusion": "failure", "id": 1}, {"conclusion": "success", "id": 2}, {"conclusion": "success", "id": 3}]
        self.assertEqual(A.first_green(runs)["id"], 2)
        self.assertIsNone(A.first_green([]))
        self.assertIsNone(A.first_green(None))

    def test_runs_all_untracked_keeps_runs_whose_every_observation_is(self):
        run1, run2 = {"databaseId": 1}, {"databaseId": 2}
        obs = {"k1": {"workflow": "W", "run": run1, "key": "k1"}, "k2": {"workflow": "W", "run": run1, "key": "k2"},
               "k3": {"workflow": "W", "run": run2, "key": "k3"}, "k4": {"workflow": "W", "run": run2, "key": "k4"}}
        untracked = {"k1": ({}, "why1"), "k2": ({}, "why2"), "k3": ({}, "why3")}
        self.assertEqual(A.runs_all_untracked(obs, untracked), {("W", 1): "why1"})  # run 2's k4 is tracked
        self.assertEqual(A.runs_all_untracked({}, {}), {})


class RedReposPureTest(unittest.TestCase):
    def test_repo_note_and_its_diagnosis(self):
        self.assertEqual(A.repo_note({"note": "n"}), "n")
        self.assertIsNone(A.repo_note(None))
        self.assertIsNone(A.repo_note({}))
        self.assertEqual(A.note_with_diagnosis("n", ""), "n")
        self.assertEqual(A.note_with_diagnosis("n", "failing: t"), "n THIS RED'S RUN, from its log: failing: t.")

    def test_policies_of_reads_rows_skipping_blanks_and_comments(self):
        txt = "# header\n\nWf A\tno\t-\twhy a\t-\nWf B\tyes\tcmd\t\tOther\n  # c\n"
        got = A.policies_of(txt)
        self.assertEqual(got["Wf A"], {"verify_dispatch": False, "replay": None, "why": "why a", "on_missing_data": None})
        self.assertEqual(got["Wf B"], {"verify_dispatch": True, "replay": "cmd", "why": "", "on_missing_data": "Other"})
        self.assertEqual(A.policies_of(None), {})

    def test_compiled_families_keeps_named_ones_with_patterns_compiled(self):
        got = A.compiled_families({"families": [{"name": "f", "jobs": ["a.*"]}, {"jobs": ["x"]}, {"name": "g"}]})
        self.assertEqual([x["name"] for x in got], ["f", "g"])
        self.assertTrue(got[0]["_jobs"][0].search("abc"))
        self.assertEqual(got[1]["_jobs"], [])
        self.assertEqual(A.compiled_families({}), [])


if __name__ == "__main__":
    unittest.main()
