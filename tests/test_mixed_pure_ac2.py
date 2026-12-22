"""The pure decisions split out of mixed functions (ac-mixed-2, 2026-12-22): each runs on plain values, no fake."""
import os, sys, types, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class PrepushCheckPureTest(unittest.TestCase):
    def test_renamed_paths_are_the_old_side_of_r_entries_only(self):
        out = "R087\0old/a.py\0new/a.py\0M\0keep.py\0D\0gone.py\0R100\0b\0c\0"
        self.assertEqual(A.renamed_paths(out), {"old/a.py", "b"})
        self.assertEqual(A.renamed_paths(""), set())

    def test_blob_shas_marks_missing_and_strips(self):
        self.assertEqual(A.blob_shas(["a:x", "a:y"], ["abc123 ", "a:y missing"]), {"a:x": "abc123", "a:y": None})

    def test_revert_trailer_shas_reads_every_revert_line(self):
        log = "Revert x\n\nThis reverts commit abcdef1234.\n\0plain\0This reverts commit 0123456789abcdef0123456789abcdef01234567\0"
        self.assertEqual(A.revert_trailer_shas(log), {"abcdef1234", "0123456789abcdef0123456789abcdef01234567"})
        self.assertEqual(A.revert_trailer_shas("This reverts commit abc\0"), set())  # under 7 hex digits

    def test_absent_at_names_the_paths_with_no_blob_at_head(self):
        self.assertEqual(A.head_specs("h", ["a", "b/c"]), ["h:a", "h:b/c"])
        self.assertEqual(A.absent_at("h", {"h:a": "abc", "h:b/c": None}), {"b/c"})
        self.assertEqual(A.absent_at("h", {}), set())

    def test_retires_paths_strips_and_skips_blank_lines(self):
        self.assertEqual(A.retires_paths("a/b.py\n \nc.py \0\0d.py\0"), {"a/b.py", "c.py", "d.py"})
        self.assertEqual(A.retires_paths("\0"), set())

    def test_substantive_lines_keeps_substantive_lines_and_skips_headers(self):
        diff = "--- a/f\n+++ b/f\n@@ -1 +1 @@\n-old line\n+new line\n+}\n- \n context\n"
        self.assertEqual(A.substantive_lines(diff), ({"old line"}, {"new line"}))

    def test_outside_problem_names_the_files_outside_the_allowed_set(self):
        files = [("M", "src/a.py"), ("M", "docs/b.md"), ("A", "src/c.py")]
        got = A.outside_problem(files, ["src/"])
        self.assertEqual(got, "1 file(s) outside the allowed set ['src/']: docs/b.md")
        self.assertIsNone(A.outside_problem(files, ["src/", "docs/"]))
        self.assertIsNone(A.outside_problem(files, []))  # no allowed set: no limit

    def test_reverts_refusal_declares_only_the_files_already_gone(self):
        reverts = [("a.py", "c1"), ("b.py", "c2")]
        msg = A.reverts_refusal(reverts, {"b.py"}, 1, "origin/main")
        self.assertIn("2 file(s) would be reverted", msg)
        self.assertIn("`git rebase origin/main`", msg)
        self.assertIn("a.py (undoes c1), b.py (undoes c2)", msg)
        self.assertIn("(here: Retires: b.py)", msg)
        self.assertNotIn("Retires:", A.reverts_refusal(reverts, set(), 1, "origin/main"))

    def test_pushed_ranges_take_branch_pushes_against_main_or_the_old_tip(self):
        zero = A.ZERO
        lines = [f"refs/heads/x L1 refs/heads/x R1", "short line", f"refs/heads/y {zero} refs/heads/y R2",
                 "refs/tags/t L3 refs/tags/t R3", "refs/heads/z L4 refs/heads/z " + zero]
        self.assertEqual(A.pushed_ranges(lines, "refs/remotes/origin/main", True),
                         [("refs/remotes/origin/main", "L1"), ("refs/remotes/origin/main", "L4")])
        self.assertEqual(A.pushed_ranges(lines, "refs/remotes/origin/main", False), [("R1", "L1")])  # a new branch has no tip


class OverlapCheckPureTest(unittest.TestCase):
    GEN = [{"paths": ["t/order.tsv"], "order_sensitive": True}, {"paths": ["t/snap/*"], "merge": "regen"},
           {"paths": ["t/derived.md"], "merge": "derived"}]
    DROP = [{"paths": ["t/carry.tsv"]}]

    def test_merge_tree_conflicts_lists_files_only_on_exit_one(self):
        self.assertEqual(A.merge_tree_conflicts(1, "treeoid\na.py\n\nb.py\n"), ["a.py", "b.py"])
        self.assertEqual(A.merge_tree_conflicts(1, "treeoid\n"), ["(a file both change)"])
        self.assertIsNone(A.merge_tree_conflicts(0, "treeoid\n"))
        self.assertIsNone(A.merge_tree_conflicts(129, ""))  # an old git: cannot tell

    def test_held_among_holds_on_sources_and_only_strict_order_sensitive_generated(self):
        paths = ["src/a.py", "t/order.tsv", "t/snap/x", "t/carry.tsv", "t/derived.md"]
        self.assertEqual(A.held_among(self.GEN, self.DROP, paths, False), ["src/a.py"])
        self.assertEqual(A.held_among(self.GEN, self.DROP, paths, True), ["src/a.py", "t/order.tsv"])

    def test_conflicting_among_drops_generated_unless_strict_which_drops_only_derived(self):
        files = ["src/a.py", "t/order.tsv", "t/derived.md", "t/carry.tsv"]
        self.assertEqual(A.conflicting_among(self.GEN, self.DROP, files, False), ["src/a.py"])
        self.assertEqual(A.conflicting_among(self.GEN, self.DROP, files, True), ["src/a.py", "t/order.tsv"])
        self.assertIsNone(A.conflicting_among(self.GEN, self.DROP, ["t/derived.md"], True))

    def test_ordered_among_keeps_the_declared_order_sensitive_files(self):
        self.assertEqual(A.ordered_among(self.GEN, ["src/a.py", "t/order.tsv", "t/snap/x"]), ["t/order.tsv"])


class RunExplainPureTest(unittest.TestCase):
    INCIDENTS = [
        {"name": "Actions degraded", "shortlink": "https://stspg.io/a", "created_at": "2026-11-09T10:00:00+00:00",
         "resolved_at": "2026-11-09T11:00:00+00:00"},
        {"name": "Git ops", "id": "g", "created_at": "2026-11-09T10:00:00+00:00", "resolved_at": None},
        {"name": "Hooks", "components": [{"name": "Actions"}], "id": "h", "created_at": "2026-11-09T10:00:00+00:00"}]

    def test_incident_lines_keep_the_actions_incidents_overlapping_the_window(self):
        got = A.actions_incident_lines(self.INCIDENTS, "2026-11-09T10:30:00Z", "2026-11-09T10:40:00Z")
        self.assertEqual(got, ["Actions degraded (https://stspg.io/a)", "Hooks (h)"])  # Hooks names Actions by a component, still open
        self.assertEqual(A.actions_incident_lines(self.INCIDENTS, "2026-11-09T13:00:00Z", None), ["Hooks (h)"])  # the resolved one is over

    def test_incident_lines_are_empty_for_a_bound_that_is_no_time(self):
        self.assertEqual(A.actions_incident_lines(self.INCIDENTS, "yesterday", None), [])

    def test_never_created_report_names_the_missing_jobs_and_incidents(self):
        label, why = A.never_created_report(["promote-image"], ["Actions degraded (x)"])
        self.assertEqual(label, "never created: promote-image")
        self.assertEqual(why, "GitHub-side: every job the run created passed, yet the run failed; never created: "
                              "promote-image; githubstatus: Actions degraded (x) -- not a code red")
        label, why = A.never_created_report([], [])
        self.assertEqual(label, "run failed with every job green")
        self.assertIn("; a job GitHub never created? -- not a code red", why)

    def test_first_line_or_step_names_a_job_by_its_line_else_its_failing_step(self):
        self.assertEqual(A.first_line_or_step(["boom", "x"], []), "boom")
        self.assertEqual(A.first_line_or_step([], [{"name": "Run tests"}]), "step failed: Run tests")
        self.assertEqual(A.first_line_or_step([], []), "")

    def test_job_report_lines_order_key_error_lines_then_notes(self):
        self.assertEqual(A.job_report_lines("unit", "test", "why", ["l1"], "key", [None, "note"]),
                         ["  [test] unit: why", "      red key: key", "      l1", "note"])
        self.assertEqual(A.job_report_lines("unit", "infra", "why", [], None, [None, None]), ["  [infra] unit: why"])


class QueueRecheckPureTest(unittest.TestCase):
    def test_a_change_may_be_out_of_the_builds_reach_only_when_no_path_is_compiled(self):
        build = {"projects": ["worker", "."]}
        self.assertTrue(A.may_be_out_of_reach(build, ["scripts/x.sh", "docs/y.md"]))
        self.assertFalse(A.may_be_out_of_reach(build, ["docs/y.md", "worker/src/main/A.scala"]))
        self.assertFalse(A.may_be_out_of_reach(build, ["worker/notes.txt"]))  # a project directory is the build's
        self.assertFalse(A.may_be_out_of_reach(build, ["Dockerfile"]))  # a root file but Markdown
        self.assertTrue(A.may_be_out_of_reach(build, ["README.md"]))
        self.assertFalse(A.may_be_out_of_reach(None, ["scripts/x.sh"]))  # the build cannot be read
        self.assertFalse(A.may_be_out_of_reach(build, []))

    def test_grep_names_are_the_distinct_sorted_file_names(self):
        self.assertEqual(A.grep_names(["a/x.sh", "b/x.sh", "c/y.md"]), ["-e", "x.sh", "-e", "y.md"])

    def test_flags_answered_are_the_case_arms_the_hook_has(self):
        text = "case $1 in\n  --plan) ...;;\n  --lint-plan) ...;;\nesac"
        self.assertEqual(A.flags_answered(text, ("--plan", "--compile-plan", "--lint-plan")), ["--plan", "--lint-plan"])

    def test_checks_in_plan_takes_each_modes_own_rule(self):
        self.assertEqual(A.checks_in_plan("--coupling-plan", ["x"], set(), frozenset()), {"the whole production tree"})
        self.assertEqual(A.checks_in_plan("--quality-plan", [], set(), frozenset()), set())
        self.assertEqual(A.checks_in_plan("--plan", ["a", "shellcheck"], {"a"}, frozenset({"shellcheck"})), {"a"})
        self.assertEqual(A.checks_in_plan("--lint-plan", ["a", "b"], {"a"}, frozenset()), {"b"})
        self.assertEqual(A.checks_in_plan("--compile-plan", ["m/Test/compile"], {"m/Test/compile"}, frozenset()), {"m/Test/compile"})

    def test_per_file_checks_add_sbt_and_script_tests_by_what_the_hook_answers(self):
        base = A.PER_FILE_CHECKS
        self.assertEqual(A.per_file_checks([]), base)
        self.assertEqual(A.per_file_checks(["--coupling-plan", "--quality-plan"]), base | {"sbt"})
        self.assertEqual(A.per_file_checks(["--coupling-plan"]), base)  # one whole-tree mode is not enough
        self.assertEqual(A.per_file_checks(["--script-test-plan"]), base | {"scripttests"})

    def test_build_file_names_are_project_files_but_target_and_the_root_sbt_files(self):
        project = "project/plugins.sbt\nproject/target/x.class\nproject/Dependencies.scala\n"
        root = "build.sbt\nREADME.md\nsettings.sbt\n"
        self.assertEqual(A.build_file_names(project, root),
                         ["project/plugins.sbt", "project/Dependencies.scala", "build.sbt", "settings.sbt"])
        self.assertEqual(A.build_file_names("", ""), [])

    def test_queueing_is_allowed_unless_follow_no_watch_or_the_knob_is_zero(self):
        ns = lambda **kw: types.SimpleNamespace(**kw)
        self.assertTrue(A.queueing_allowed(ns(), "1"))
        self.assertTrue(A.queueing_allowed(ns(follow=False, no_watch=False), ""))
        self.assertFalse(A.queueing_allowed(ns(follow=True), "1"))
        self.assertFalse(A.queueing_allowed(ns(no_watch=True), "1"))
        self.assertFalse(A.queueing_allowed(ns(), "0"))

    def test_patch_id_word_is_the_first_word_when_git_succeeded(self):
        self.assertEqual(A.patch_id_word(0, "abc123 def456\n"), "abc123")
        self.assertEqual(A.patch_id_word(0, ""), "")  # an empty diff has no id: the same on both sides
        self.assertIsNone(A.patch_id_word(1, "abc123 def456\n"))


class RedFixCheckPureTest(unittest.TestCase):
    OK, REFUSED = {"ok": True}, {"ok": False, "why": "it touches nothing x reads (a)"}

    def test_value_judgment_counts_a_local_or_unknown_value_and_caches_only_a_known_local(self):
        self.assertEqual(A.value_judgment("local", True, None), ({"local"}, {"local": {"ok": True, "why": "local"}}, {}))
        self.assertEqual(A.value_judgment("2717", False, None), ({"2717"}, {}, {}))  # an unknown red is not cached

    def test_value_judgment_follows_the_reds_verdict(self):
        self.assertEqual(A.value_judgment("7", True, self.OK), ({"7"}, {"7": {"ok": True}}, {}))
        self.assertEqual(A.value_judgment("7", True, self.REFUSED), (set(), {"7": self.REFUSED}, {"7": self.REFUSED["why"]}))

    def test_first_counting_is_the_first_red_that_reads_the_commit_else_the_last(self):
        other = {"ok": False, "why": "other"}
        self.assertIs(A.first_counting([self.REFUSED, self.OK, other]), self.OK)
        self.assertIs(A.first_counting([self.REFUSED, other]), other)

    def test_refused_values_leave_out_the_per_red_verdicts_and_the_counted(self):
        fresh = {"7": self.REFUSED, "red:k": self.REFUSED, "8": {"ok": True}}
        self.assertEqual(A.refused_values(fresh), [("7", self.REFUSED["why"])])

    def test_red_fix_verdict_counts_unless_every_path_is_plainly_unread(self):
        rd = {"files": set(), "tops": {}, "text": "", "broad": False, "named": set()}
        self.assertEqual(A.red_fix_verdict({"key": "k"}, None, ["docs/a.md"]), {"ok": True})  # unread: unsure counts
        self.assertEqual(A.red_fix_verdict({"key": "k"}, rd, []), {"ok": True})
        got = A.red_fix_verdict({"key": "k", "kind": "test"}, rd, ["docs/a.md", ".github/workflows/x.yml"])
        self.assertFalse(got["ok"])
        self.assertIn("(docs/a.md, .github/workflows/x.yml)", got["why"])

    def test_current_verdicts_drop_other_rules_and_non_verdicts(self):
        cache = {"a": {"ok": True, "rules": A.FIX_RULES}, "b": {"ok": True, "rules": A.FIX_RULES - 1}, "c": "x"}
        self.assertEqual(A.current_verdicts(cache), {"a": {"ok": True, "rules": A.FIX_RULES}})

    def test_cache_with_stamps_the_fresh_verdicts_over_the_old(self):
        got = A.cache_with({"a": {"ok": True, "rules": 1}}, {"a": {"ok": False}, "b": {"ok": True}})
        self.assertEqual(got, {"a": {"ok": False, "rules": A.FIX_RULES}, "b": {"ok": True, "rules": A.FIX_RULES}})

    def test_workflow_paths_are_the_yaml_files_under_dot_github(self):
        files = [".github/workflows/a.yml", ".github/actions/b/action.yaml", ".github/CODEOWNERS", "src/c.yml"]
        self.assertEqual(A.workflow_paths(files), files[:2])

    def test_unshared_paths_are_those_only_the_failing_steps_name(self):
        files = ["scripts/own.sh", "scripts/shared.sh", "README.md"]
        wf = (".github/workflows/w.yml", "jobs:\n  t:\n    - run: scripts/own.sh\n    - run: scripts/shared.sh\n")
        texts = {".github/workflows/o.yml": "run: scripts/shared.sh"}
        steps = [("", ["    - run: scripts/own.sh"])]
        part = "run: scripts/own.sh scripts/shared.sh"
        self.assertEqual(A.unshared_paths(files, texts, wf, part, steps), {"scripts/own.sh"})

    def test_failing_part_drops_comments_and_blank_lines(self):
        self.assertEqual(A.failing_part([("timeout: 5", ["  # c\n  run: x  ", ""])]), "timeout: 5\n  run: x")
        self.assertIsNone(A.failing_part([]))


class JobLogPureTest(unittest.TestCase):
    def test_failure_line_is_the_last_line_of_the_first_stream_that_has_one(self):
        self.assertEqual(A.failure_line(1, "", "out1\nout2\n"), "out2")
        self.assertEqual(A.failure_line(1, "err1\nerr2\n", "out"), "err2")
        self.assertEqual(A.failure_line(7, "  \n", ""), "exit 7")
        self.assertEqual(len(A.failure_line(1, "x" * 500)), 200)

    def test_lines_by_job_groups_by_the_first_tab_field(self):
        text = "a\tstep\tl1\nb\tstep\tl2\nbare line\na\tstep\tl3"
        self.assertEqual(A.lines_by_job(text), {"a": ["a\tstep\tl1", "a\tstep\tl3"], "b": ["b\tstep\tl2"], "?": ["bare line"]})

    def test_hook_verdict_lines_need_a_blocked_or_failed_line_then_keep_the_failing_checks(self):
        log = "j\tstep\t2026-11-01T00:00:00Z ok\nj\tstep\t2026-11-01T00:00:01Z blocked by: scripttests\nj\tstep\t\u2717 row\n"
        got = A.hook_verdict_lines(log, 5)
        self.assertEqual(len(got), 2)
        self.assertIn("blocked by: scripttests", got[0])
        self.assertEqual(A.hook_verdict_lines("j\tstep\t\u2717 row\n", 5), [])  # no hook verdict: a subtest's own failure
        self.assertEqual(len(A.hook_verdict_lines(log, 0)), 0)

    def test_job_name_and_lines_of_find_a_jobs_lines_by_name_or_containment(self):
        self.assertEqual(A.job_name({"name": "unit", "databaseId": 1}), "unit")
        self.assertEqual(A.job_name("unit"), "unit")
        per = {"unit (ubuntu)": ["l"], "e2e": ["x"]}
        self.assertEqual(A.lines_of(per, "e2e"), ["x"])
        self.assertEqual(A.lines_of(per, "unit"), ["l"])
        self.assertEqual(A.lines_of(per, "other"), [])

    def test_runner_lost_lines_keep_the_annotations_that_say_the_runner_went_away(self):
        said = ["The runner has received a shutdown signal.", "Process completed with exit code 1."]
        got = A.runner_lost_lines({"name": "unit", "runner_name": None}, said)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(A.RUNNER_LOST_MARK + said[0]))
        self.assertTrue(got[0].endswith("(job unit, runner unnamed)"))


class OnMainPureTest(unittest.TestCase):
    def test_landed_without_reading_settles_a_missing_head_and_the_same_commit_only(self):
        self.assertIs(A.landed_without_reading("a", None), A.Landed.UNKNOWN)
        self.assertIs(A.landed_without_reading("a", ""), A.Landed.UNKNOWN)
        self.assertIs(A.landed_without_reading("a", "a"), A.Landed.LANDED)
        self.assertIsNone(A.landed_without_reading("a", "b"))  # git must say

    def test_first_carrying_is_the_first_walked_commit_with_the_patch(self):
        self.assertEqual(A.first_carrying(["c1", "c2", "c3"], {"c2": "p", "c3": "p"}, "p"), "c2")
        self.assertIsNone(A.first_carrying(["c1"], {"c1": "q"}, "p"))
        self.assertIsNone(A.first_carrying([], {}, "p"))

    def test_commit_by_patch_id_inverts_the_pairs_and_the_later_commit_wins(self):
        self.assertEqual(A.commit_by_patch_id("p1 c1\np2 c2\np1 c3\nnoise\n"), {"p1": "c3", "p2": "c2"})


class JvmReapPureTest(unittest.TestCase):
    LIMITS = A.SbtLimits(stall_min=20, idle_min=120, idle_pressure_min=30, swap_floor_mb=1000, progress_cpu_per_min=1.0)

    def test_serving_ended_names_the_end_that_is_dead(self):
        serve = (11, 22, "sbt test")
        self.assertEqual(A.serving_ended(serve, True, True), [])
        self.assertEqual(A.serving_ended(serve, False, True), ["serving `sbt test` for sbt-warm pid 11, which ended"])
        self.assertEqual(A.serving_ended(serve, True, False), ["serving `sbt test` for owner pid 22, which ended"])

    def test_idle_minutes_is_none_when_the_server_starts_over_else_the_minutes_since_it_was_idle(self):
        rec = {"cpu": 100.0, "at": 0, "since": 0}
        self.assertIsNone(A.idle_minutes({}, 100.0, 60, 1.0))  # no record
        self.assertIsNone(A.idle_minutes(rec, 100.0, 31 * 60, 1.0))  # the sample is too old to compare
        self.assertIsNone(A.idle_minutes(rec, 160.0, 600, 1.0))  # it worked: 6 CPU s a minute
        self.assertEqual(A.idle_minutes(rec, 100.1, 600, 1.0), 10.0)

    def test_a_stalled_command_and_a_detached_idle_server_by_the_limits(self):
        clients = {"/wt": [42]}
        self.assertEqual(A._no_cpu_reasons(19, "/wt", clients, None, (), None, self.LIMITS), [])
        self.assertEqual(A._no_cpu_reasons(20, "/wt", clients, None, (), None, self.LIMITS),
                         ["a command running (sbtn pid 42) and no CPU for 20 min"])
        self.assertEqual(A._no_cpu_reasons(119, "/wt", {}, 1, set(), 5000, self.LIMITS), [])
        self.assertEqual(A._no_cpu_reasons(120, "/wt", {}, 1, set(), 5000, self.LIMITS), ["detached, no client and idle for 120 min"])
        self.assertEqual(A._no_cpu_reasons(30, "/wt", {}, 1, set(), 500, self.LIMITS),
                         ["detached, no client and idle for 30 min (swap free 500 MB)"])  # low swap: the shorter limit
        self.assertEqual(A._no_cpu_reasons(500, "/wt", {}, 1, {"/wt"}, 5000, self.LIMITS), [])  # sbt-warm keeps it
        self.assertEqual(A._no_cpu_reasons(500, "/wt", {}, 4242, set(), 5000, self.LIMITS), [])  # not detached

    def test_busy_now_names_the_first_row_above_the_limit(self):
        row = lambda pcpu: types.SimpleNamespace(pcpu=pcpu)
        self.assertEqual(A.busy_now([row(1.0), row(9.5)], 5.0), "busy now (9.5% CPU), not idle")
        self.assertIsNone(A.busy_now([row(5.0)], 5.0))
        self.assertIsNone(A.busy_now([], 5.0))


class AlertsPureTest(unittest.TestCase):
    def test_a_lapsed_alert_is_gone_or_read_and_quiet_past_the_limit(self):
        e = {"at": 100}
        self.assertTrue(A.alert_lapsed(None, False, 200, 50))
        self.assertTrue(A.alert_lapsed(e, True, 200, 50))
        self.assertFalse(A.alert_lapsed(e, True, 150, 50))  # quiet exactly the limit: still live
        self.assertFalse(A.alert_lapsed(e, False, 10_000, 50))  # unread: never quiet
        self.assertFalse(A.alert_lapsed({}, True, 40, 50))  # no `at`: from time 0


class RedFixCandidatesPureTest(unittest.TestCase):
    def test_predates_red_by_the_commits_when_the_clone_could_tell_else_by_the_clock(self):
        self.assertTrue(A.predates_red(A.Landed.LANDED, None, None))
        self.assertFalse(A.predates_red(A.Landed.NOT_LANDED, 0, 10_000))  # the commits say it did not, whatever the time
        self.assertTrue(A.predates_red(A.Landed.UNKNOWN, 1000, 1000 + 3601))
        self.assertFalse(A.predates_red(A.Landed.UNKNOWN, 1000, 1000 + 3600))
        self.assertFalse(A.predates_red(A.Landed.UNKNOWN, None, 10_000))

    def test_aside_by_sha_matches_a_prefix_either_way(self):
        self.assertTrue(A.aside_by_sha("abcdef1234", {"abcdef"}))
        self.assertTrue(A.aside_by_sha("abc", {"abcdef1234"}))
        self.assertFalse(A.aside_by_sha("abd", {"abcdef"}))
        self.assertFalse(A.aside_by_sha("abc", set()))


if __name__ == "__main__":
    unittest.main()
