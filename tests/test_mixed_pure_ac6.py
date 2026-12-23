"""The pure decisions split out of mixed functions (ac-mixed-6, 2026-12-23): each runs on plain values, no fake."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class ConditionsAndRedFixReadTest(unittest.TestCase):
    def test_a_condition_is_probed_by_the_role_that_opened_it_and_the_laptop_also_probes_a_token(self):
        self.assertTrue(A.probes_on("tunnel", "sync", "sync"))
        self.assertFalse(A.probes_on("tunnel", "server", "sync"))
        self.assertFalse(A.probes_on("tunnel", "sync", "server"))
        self.assertTrue(A.probes_on("token", "server", "sync"))  # the processor's socket is the laptop's
        self.assertFalse(A.probes_on("token", "sync", "server"))

    def test_steps_in_jobs_lists_each_failed_step_once_and_nothing_for_an_unread_run(self):
        rec = {"a": ["s2", "s1"], "b": ["s1"], "c": ["x"], "d": None}
        self.assertEqual(A.steps_in_jobs(rec, ["a", "b", "d", "gone"]), ["s1", "s2"])
        self.assertEqual(A.steps_in_jobs({}, ["a"]), [])
        self.assertEqual(A.steps_in_jobs(None, ["a"]), [])


class RedFixesPureTest(unittest.TestCase):
    def test_unstamped_shas_are_the_landed_shas_that_carry_no_landed_at(self):
        entries = [{"landed_sha": "a"}, {"landed_sha": "b", "landed_at": 5}, {"status": "open"}, {"landed_sha": ""}]
        self.assertEqual(A.unstamped_shas(entries), ["a"])

    def test_listed_shas_are_what_rev_list_printed_unless_it_failed(self):
        self.assertEqual(A.listed_shas(0, "a\nb\n"), ["a", "b"])
        self.assertEqual(A.listed_shas(128, "a\n"), [])

    def test_candidate_runs_are_the_undecided_newer_runs_of_the_workflow_and_none_without_a_base_or_snapshot(self):
        snap = {"gate": [{"name": "ci", "runs": [{"status": "in_progress", "databaseId": 9, "headSha": "n"},
                                                 {"status": "completed", "databaseId": 8, "headSha": "m"},
                                                 {"status": "in_progress", "databaseId": 3, "headSha": "o"}]}], "outside": []}
        d = {"workflow": "ci", "last_run": {"databaseId": 5, "headSha": "base"}}
        self.assertEqual([r["databaseId"] for r in A.candidate_runs(d, snap)], [9])
        self.assertEqual(A.candidate_runs({"workflow": "ci", "last_run": {}}, snap), [])
        self.assertEqual(A.candidate_runs(d, None), [])
        self.assertEqual(A.candidate_runs({"workflow": "other", "last_run": d["last_run"]}, snap), [])

    def test_keyed_reds_sort_what_they_saw_and_leave_out_a_key_with_nothing_set_aside(self):
        keyed = A.KeyedReds()
        keyed.add({"id": "i1", "data": {"key": "k", "runs": [2, 1], "refuted": ["z"]}})
        keyed.add({"id": "i2", "data": {"runs": [3], "unverified": ["y"]}})
        keyed.add({"id": "i3", "data": {"key": "k2", "runs": [4]}})
        self.assertEqual(keyed.sorted_runs(), {"k": ["1", "2"], "i2": ["3"], "k2": ["4"]})
        self.assertEqual(keyed.sorted_aside(), {"k": ["z"], "i2": ["y"]})

    def test_a_queued_entry_with_no_stamp_is_recent_as_landed_just_now_and_an_old_one_is_not(self):
        now = 1_000_000_000.0
        self.assertTrue(A._recent_entry({"status": "landed"}, now))
        self.assertTrue(A._recent_entry({"status": "landed", "landed_at": "2001-09-09T01:46:40Z"}, now + 86400))
        self.assertFalse(A._recent_entry({"status": "landed", "landed_at": "2001-09-09T01:46:40Z"}, now + 8 * 86400))
        self.assertFalse(A._recent_entry({"status": "landed", "landed_at": "garbage"}, now))
        self.assertFalse(A._recent_entry({"status": "cancelled"}, now))


class RedEarlyReadPureTest(unittest.TestCase):
    def test_running_runs_are_the_in_progress_runs_on_main_with_an_id_the_gate_first(self):
        snap = {"gate": [{"name": "ci", "runs": [{"status": "in_progress", "databaseId": 1},
                                                 {"status": "completed", "databaseId": 2},
                                                 {"status": "in_progress", "databaseId": 3, "headBranch": "dev"}]}],
                "outside": [{"name": "nightly", "runs": [{"status": "in_progress", "databaseId": 4}]}]}
        self.assertEqual([(w, r["databaseId"], g) for w, r, g in A.running_runs(snap)], [("ci", 1, True), ("nightly", 4, False)])
        self.assertEqual(A.running_runs(None), [])

    def test_test_sigs_keep_only_the_test_shaped_failures(self):
        self.assertEqual(A.test_sigs([("j1", "test", "boom"), ("j2", "infra", "x"), ("j3", "test", None)]),
                         [{"job": "j1", "kind": "test", "line": "boom"}, {"job": "j3", "kind": "test", "line": ""}])

    def test_early_stamp_names_the_run_and_briefs_the_fixer_with_the_first_lines(self):
        stamp = A.early_stamp({"databaseId": 7, "number": 12, "attempt": 2}, 50.0, [f"l{i}" for i in range(40)])
        self.assertEqual((stamp["run"], stamp["number"], stamp["attempt"], stamp["seen_at"]), (7, 12, 2, 50.0))
        self.assertIn("run #12 (attempt 2)", stamp["brief"])
        self.assertIn("l15", stamp["brief"])
        self.assertNotIn("l16", stamp["brief"])

    def test_with_early_gives_each_observation_the_early_record_of_its_run(self):
        obs = {"k1": {"run": {"databaseId": 1}}, "k2": {"run": {"databaseId": 2}}}
        self.assertEqual(A.with_early(obs, {1: {"number": 9}}), {"k1": {"run": {"databaseId": 1}, "early": {"number": 9}},
                                                                 "k2": {"run": {"databaseId": 2}, "early": None}})

    def test_an_early_observation_attaches_to_no_red_a_completed_run_opened(self):
        seen = {"free": 1, "early red": 2, "completed red": 3}
        active = {"early red": {"data": {"early": {"run": 1}}}, "completed red": {"data": {}}}
        self.assertEqual(A.attachable(seen, active), {"free": 1, "early red": 2})

    def test_fate_of_an_early_red_by_what_its_run_became(self):
        e = {"run": 5, "number": 9, "attempt": 1}
        done = {"status": "completed", "conclusion": "failure"}
        self.assertEqual(A.fate_of(e, None, 6, 1), ("withdraw", "its run #9 is gone from main's runs and a newer one decided"))
        self.assertEqual(A.fate_of(e, None, 5, 1), ("keep", ""))
        self.assertEqual(A.fate_of(e, {"status": "in_progress"}, 5, 2), ("withdraw", "a rerun (attempt 2) of #9 is clearing it"))
        self.assertEqual(A.fate_of(e, {"status": "in_progress"}, 5, 1), ("withdraw", "run #9 no longer shows the failure"))
        self.assertEqual(A.fate_of(e, dict(done, conclusion="cancelled"), 5, 1)[0], "withdraw")
        self.assertEqual(A.fate_of(e, done, 5, 1)[0], "settle")


class ProcessWatchPureTest(unittest.TestCase):
    def test_rss_gb_named_reads_the_entry_for_the_name_and_skips_a_broken_one(self):
        self.assertEqual(A.rss_gb_named("java=8, node=3.5", "node"), 3.5)
        self.assertEqual(A.rss_gb_named("java=oops,java=2", "java"), 2.0)
        self.assertEqual(A.rss_gb_named("", "node"), A.WP_RSS_GB)

    def test_limits_of_prefers_the_ceiling_a_process_sets_itself_then_the_governor_charge(self):
        gb = 1024 * 1024
        plain = {"name": "node"}
        self.assertEqual(A.limits_of(plain, None, 4.0), (4 * gb, "past 4 GB", A.WP_CPU_PCT))
        self.assertEqual(A.limits_of(dict(plain, ceiling=(100, "-Xmx")), None, 4.0)[1], "past -Xmx + margin")
        rss, said, cpu = A.limits_of(plain, {"mem": 9, "cores": 5}, 4.0)
        self.assertEqual((rss, cpu), (9 * gb, 500.0))
        self.assertIn("governor charge 9 GB", said)
        self.assertEqual(A.limits_of(plain, {"mem": 1, "cores": 0}, 4.0)[0], 4 * gb)  # a smaller charge never lowers it

    def test_record_of_keeps_the_record_of_the_same_command_and_starts_afresh_for_another(self):
        kept = {"name": "a", "rss": [[1, 2]], "hot_since": 3}
        self.assertIs(A.record_of(kept, "a"), kept)
        self.assertEqual(A.record_of(kept, "b"), {"name": "b", "rss": [], "hot_since": None})
        self.assertEqual(A.record_of(None, "b"), {"name": "b", "rss": [], "hot_since": None})

    def test_hot_since_keeps_the_first_hot_time_and_clears_when_cool(self):
        self.assertEqual(A.hot_since_of(None, 10.0, True), 10.0)
        self.assertEqual(A.hot_since_of(4.0, 10.0, True), 4.0)
        self.assertIsNone(A.hot_since_of(4.0, 10.0, False))

    def test_wp_verdict_is_clean_without_runaways_and_tells_the_first_five_with_their_fix(self):
        self.assertEqual(A.wp_verdict([], lambda pid, name: "x"), (True, "no runaway process"))
        found = [(i, f"p{i}", "why") for i in range(7)]
        ok, line = A.wp_verdict(found, lambda pid, name: f"fix {name}")
        self.assertFalse(ok)
        self.assertEqual(line.count(";"), 4)
        self.assertTrue(line.startswith("p0 pid 0: why -- fix p0"))

    def test_largest_kb_leaves_out_what_no_config_held(self):
        self.assertEqual(A.largest_kb([None, 0, 5, 9, 2]), 9)
        self.assertIsNone(A.largest_kb([None, 0]))
        self.assertIsNone(A.largest_kb([]))

    def test_a_runaway_is_told_by_its_growth_and_by_its_heat_and_the_start_time_is_utc(self):
        p = {"name": "node", "rss": [[0.0, 1000.0], [600.0, 5000.0], [1200.0, 9000.0]], "cpu": 10, "hot_since": None}
        why = A._growth_words(p, 2000.0, "past 4 GB")
        self.assertIn("RSS 0.0 GB (from 0.0 GB at 00:00Z)", why)
        self.assertIn("growing for 20 min", why)


class ProcsPureTest(unittest.TestCase):
    def test_ps_argv_asks_for_the_columns_of_the_pids_or_every_process_and_widens_on_request(self):
        self.assertEqual(A.ps_argv(("pid", "args"), (), False), ["ps", "-o", "pid=,args=", "-A"])
        self.assertEqual(A.ps_argv(("pid",), (3, 4), True), ["ps", "-ww", "-o", "pid=", "-p", "3,4"])

    def test_lsof_cwds_pairs_each_pid_line_with_its_name_line(self):
        self.assertEqual(A.lsof_cwds("p10\nn/a/b\np11\nfcwd\nn/c\n"), {10: "/a/b", 11: "/c"})
        self.assertEqual(A.lsof_cwds("n/orphan\n"), {})
        self.assertEqual(A.lsof_cwds(""), {})

    def test_candidate_pids_leave_out_system_commands_and_ourselves(self):
        table = [(1, 0, "1", "/sbin/launchd"), (2, 1, "2", "python x"), (3, 1, "3", "/Applications/Foo"), (4, 1, "4", "node y")]
        self.assertEqual(A.candidate_pids(table, 4), [2])
        self.assertEqual(A.candidate_pids(table, 99), [2, 4])


class MaintainCachePureTest(unittest.TestCase):
    def test_older_than_the_cutoff_needs_a_readable_mtime(self):
        self.assertTrue(A.is_older(5.0, 6.0))
        self.assertFalse(A.is_older(6.0, 6.0))
        self.assertFalse(A.is_older(None, 6.0))

    def test_an_expired_file_is_an_old_non_directory(self):
        self.assertTrue(A.is_expired_file(1.0, False, 2.0))
        self.assertFalse(A.is_expired_file(1.0, True, 2.0))
        self.assertFalse(A.is_expired_file(3.0, False, 2.0))
        self.assertFalse(A.is_expired_file(None, False, 2.0))

    def test_a_red_run_dir_is_a_real_directory_named_by_its_number(self):
        self.assertTrue(A.is_red_run_dir("123", False, True))
        self.assertFalse(A.is_red_run_dir("123", True, True))
        self.assertFalse(A.is_red_run_dir("123", False, False))
        self.assertFalse(A.is_red_run_dir("baseline", False, True))


class MachineAndLaptopRolePureTest(unittest.TestCase):
    def test_fixed_fields_are_the_json_object_and_none_when_it_is_anything_else(self):
        self.assertEqual(A.fixed_fields('{"cores": 4}'), {"cores": 4})
        self.assertEqual(A.fixed_fields("{broken"), {})
        self.assertEqual(A.fixed_fields("[1, 2]"), {})
        self.assertEqual(A.fixed_fields(""), {})

    def test_listed_pids_leave_out_a_word_that_is_no_number(self):
        self.assertEqual(A.listed_pids("12\n7 x\n-3\n12"), {12, 7})
        self.assertEqual(A.listed_pids(""), set())

    def test_status_text_names_the_standby_holder_else_this_machine_since_when_else_free(self):
        row = {"holder": "laptop:a"}
        self.assertEqual(A.status_text("STANDBY: b holds it", row, "h, m", "2026-12-23 10:00Z"), "STANDBY: b holds it")
        self.assertEqual(A.status_text(None, row, "mbp, m1", "2026-12-23 10:00Z"),
                         "laptop role held by this machine (mbp, m1) since 2026-12-23 10:00Z")
        self.assertEqual(A.status_text(None, {}, "h, m", "x"), "laptop role: free (the next sync pass takes it)")
        self.assertEqual(A.status_text(None, None, "h, m", "x"), "laptop role: free (the next sync pass takes it)")

    def test_take_outcome_is_taken_with_exit_0_or_says_who_holds_it_with_exit_1(self):
        self.assertEqual(A.take_outcome(True, {"holder": "x"}, "mbp (m1)"), ("TAKEN: laptop role held by mbp (m1)", 0))
        text, code = A.take_outcome(False, {"holder": "laptop:other", "expires_at": 1}, "mbp (m1)")
        self.assertEqual(code, 1)
        self.assertTrue(text.startswith("NOT TAKEN: "))
        self.assertEqual(A.take_outcome(False, None, "mbp (m1)")[1], 1)


class WaitingMergePureTest(unittest.TestCase):
    def test_left_after_drops_the_commits_that_were_dropped_and_keeps_the_order(self):
        self.assertEqual(A.left_after(["a", "b", "c"], [("b", "v"), ("x", None)]), ["a", "c"])
        self.assertEqual(A.left_after(["a"], [("a", None)]), [])
        self.assertEqual(A.left_after([], [("a", None)]), [])

    def test_dropped_line_says_how_each_commit_is_on_main(self):
        line = A.dropped_line("e1", [("c" * 40, "v" * 40), ("d" * 40, None)], "origin")
        self.assertEqual(line, "e1: 2 commit(s) already on origin/main, dropped: " + "c" * 10 + " (via " + "v" * 10 + "), " + "d" * 10 + " (via an empty pick)")

    def test_last_via_is_the_last_carrier_that_has_one(self):
        self.assertEqual(A.last_via([("a", "v1"), ("b", "v2"), ("c", None)]), "v2")
        self.assertIsNone(A.last_via([("a", None)]))
        self.assertIsNone(A.last_via([]))


class ToolsPureTest(unittest.TestCase):
    def test_vault_status_is_what_secrets_said_or_locked_by_its_words_or_unknown_with_why(self):
        self.assertEqual(A.vault_status("unlocked\n", ""), "unlocked")
        self.assertEqual(A.vault_status("locked", ""), "locked")
        self.assertEqual(A.vault_status("the vault is locked", ""), "locked")
        self.assertEqual(A.vault_status("the vault is not unlocked, locked out", ""), "unknown: the vault is not unlocked, locked out")
        self.assertEqual(A.vault_status("", " boom \n"), "unknown: boom")
        self.assertEqual(A.vault_status("", ""), "unknown: ")

    def test_exports_of_lists_only_what_exists(self):
        self.assertEqual(A.exports_of([], None), ["export AGENTCTL_ENV=1"])
        self.assertEqual(A.exports_of(["/a", "/b"], "/jdk"),
                         ['export PATH="/a:/b:$PATH"', 'export JAVA_HOME="/jdk"', "export AGENTCTL_ENV=1"])

    def test_vault_report_is_quiet_when_unlocked_and_exits_1_for_a_vault_that_stops_the_session(self):
        self.assertEqual(A.vault_report("ns", "unlocked", False), (None, 0))
        said, code = A.vault_report("ns", "locked", True)
        self.assertEqual(code, 0)
        self.assertIn("locked, not needed", said)
        self.assertEqual(A.vault_report("ns", "locked", False), ("vault ns locked: ask the user to run `! secrets unlock ns`", 1))
        self.assertEqual(A.vault_report("ns", "unknown: x", True), ("vault ns unknown: x", 1))

    def test_edited_state_sets_and_appends_fields_and_restamps(self):
        text = "# State: t\nupdated: old\nnotes: a\nnext step:\n"
        out = A.edited_state(text, [("notes=b", True), ("next step=go", False), ("new=1", False)], "NOW")
        self.assertEqual(out, "# State: t\nupdated: NOW\nnotes: a, b\nnext step: go\nnew: 1\n")

    def test_java_verdict_reports_the_first_line_of_a_java_that_runs(self):
        self.assertEqual(A.java_verdict("/j", 0, 'openjdk version "21"\nmore'), (['java: openjdk version "21"'], []))
        self.assertEqual(A.java_verdict("/j", 1, ""), ([], ["java: no java that runs (/j)"]))
        self.assertEqual(A.java_verdict(None, None, ""), ([], ["java: no java that runs (none on PATH)"]))


class QualityToolsPureTest(unittest.TestCase):
    def load(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("quality_tools", os.path.join(os.path.dirname(HERE), "quality", "tools.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_relocked_keeps_the_header_and_follows_each_pin_with_its_hashes(self):
        qt = self.load()
        text = "# header\n# more\nfoo==1.0 \\\n    --hash=sha256:old\nbar-baz==2.1\n"
        self.assertEqual(qt.lock_pins(text), [("foo", "1.0"), ("bar-baz", "2.1")])
        out = qt.relocked(text, {("foo", "1.0"): ["a1", "b2"], ("bar-baz", "2.1"): ["c3"]})
        self.assertEqual(out, "# header\n# more\nfoo==1.0 \\\n    --hash=sha256:a1 \\\n    --hash=sha256:b2\n"
                              "bar-baz==2.1 \\\n    --hash=sha256:c3\n")


class SupersededAndSessionRollPureTest(unittest.TestCase):
    def test_pids_in_a_worktree_are_those_in_it_or_below_and_not_a_sibling_by_prefix(self):
        cwds = {1: "/w/a", 2: "/w/a/sub", 3: "/w/ab", 4: "/other"}
        self.assertEqual(A.pids_in("/w/a", cwds), [1, 2])

    def test_dirty_reason_counts_the_changes_and_blames_a_failed_status(self):
        self.assertIsNone(A.dirty_reason(0, "  \n"))
        self.assertEqual(A.dirty_reason(0, " M a\n?? b\n"), "kept: the tree is not clean (2 changed/untracked)")
        self.assertEqual(A.dirty_reason(128, ""), "kept: the tree is not clean (0 changed/untracked)")

    def test_a_branch_is_deletable_unless_unnamed_protected_or_out_in_another_worktree(self):
        out = {"refs/heads/other", None}
        self.assertTrue(A.deletable_branch("feature", out))
        self.assertFalse(A.deletable_branch(None, out))
        self.assertFalse(A.deletable_branch("", out))
        self.assertFalse(A.deletable_branch("main", out))
        self.assertFalse(A.deletable_branch("other", out))

    def test_read_enough_of_a_transcript_is_all_of_it_or_an_entry_with_usage(self):
        usage = {"type": "assistant", "message": {"usage": {"input_tokens": 1}}}
        self.assertTrue(A.read_enough([], 100, 100))
        self.assertTrue(A.read_enough([usage], 10, 100))
        self.assertFalse(A.read_enough([{"type": "user"}], 10, 100))

    def test_last_context_sums_the_input_tokens_of_the_last_turn_with_usage(self):
        def turn(i, c, w):
            return {"type": "assistant", "message": {"usage": {"input_tokens": i, "cache_read_input_tokens": c, "cache_creation_input_tokens": w}}}
        self.assertEqual(A.last_context([turn(1, 1, 1), turn(10, 20, 30), {"type": "user"}]), 60)
        self.assertEqual(A.last_context([turn(1, 1, 1), {"type": "assistant", "isSidechain": True, "message": {"usage": {"input_tokens": 9}}}]), 3)
        self.assertIsNone(A.last_context([{"type": "user"}]))
        self.assertIsNone(A.last_context([]))

    def test_answers_of_are_the_last_n_answers_each_cut_to_its_end(self):
        def say(t):
            return {"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}}
        entries = [say("one"), {"type": "user", "message": {"content": "q"}}, say("two  "), say("three")]
        self.assertEqual(A.answers_of(entries, 2, 10), ["two", "three"])
        self.assertEqual(A.answers_of(entries, 3, 3), ["one", "two", "ree"])
        self.assertEqual(A.answers_of([], 3, 3), [])

    def test_worktree_report_tells_the_branch_head_and_the_first_fifteen_dirty_files(self):
        status = "".join(f" M f{i}\n" for i in range(20)) + "\n"
        lines = A.worktree_report("~/w", "abc123 subject\n", "", status)
        self.assertEqual(lines[0], "worktree: ~/w, branch (detached), HEAD abc123 subject")
        self.assertEqual(lines[1], "dirty files (20):")
        self.assertEqual(len(lines), 2 + 15)
        self.assertEqual(A.worktree_report("~/w", "h s", "main\n", ""), ["worktree: ~/w, branch main, HEAD h s", "dirty files: none"])


class RunVerdictPureTest(unittest.TestCase):
    def test_takes_artifacts_are_the_identity_takes_ones(self):
        arts = [{"name": "identity-takes-pl"}, {"name": "logs"}, {}, {"name": "identity-takes-de"}]
        self.assertEqual(A.takes_artifacts(arts), ["identity-takes-pl", "identity-takes-de"])

    def test_takes_header_says_all_green_or_which_rows_failed(self):
        self.assertEqual(A.takes_header("run o/r#1", [1, 2], []), "run o/r#1: takes rows ended (2): all green")
        self.assertEqual(A.takes_header("run o/r#1", [1, 2], ["a", "b"]), "run o/r#1: takes rows ended (2): failed: a, b")

    def test_verdict_lines_are_indented_per_artifact_in_name_order(self):
        self.assertEqual(A.verdict_lines({"b": "x\ny", "a": "z"}), ["  [a] z", "  [b] x", "  [b] y"])
        self.assertEqual(A.verdict_lines({}), [])

    def test_a_measure_run_is_done_when_it_completed_or_all_its_takes_rows_did(self):
        done, running = {"status": "completed"}, {"status": "in_progress"}
        self.assertTrue(A.takes_ended(done, []))
        self.assertTrue(A.takes_ended(running, [{"status": "completed"}, {"status": "completed"}]))
        self.assertFalse(A.takes_ended(running, [{"status": "completed"}, {"status": "in_progress"}]))
        self.assertFalse(A.takes_ended(running, []))

    def test_completed_run_is_green_for_success_skipped_neutral_and_names_the_failed_jobs(self):
        d = {"conclusion": "failure", "jobs": [{"name": "a", "conclusion": "failure"}, {"name": "b", "conclusion": "success"},
                                               {"name": "c", "conclusion": "timed_out"}]}
        line, ok, failed = A.completed_run("run o/r#1", d)
        self.assertEqual((line, ok, [j["name"] for j in failed]), ("run o/r#1: failure; failed: a, c", False, ["a", "c"]))
        self.assertEqual(A.completed_run("h", {"conclusion": "neutral"}), ("h: neutral", True, []))
        self.assertEqual(A.completed_run("h", {}), ("h: unknown", False, []))

    def test_polling_pids_are_other_programs_sleep_loops_on_this_run_only(self):
        table = [(1, 0, "", "sh -c while sleep 5; do gh run view 77; done"),
                 (2, 0, "", "agentctl wait sleep run view 77"),
                 (3, 0, "", "sh -c sleep 5; gh run view 770"),
                 (4, 0, "", "gh run view 77"),
                 (5, 0, "", "sh -c sleep 5; curl runs/77"),
                 (6, 0, "", "sh -c sleep 5; gh run view 77")]
        self.assertEqual(A.polling_pids(table, 77, (6,)), [1, 5])


if __name__ == "__main__":
    unittest.main()
