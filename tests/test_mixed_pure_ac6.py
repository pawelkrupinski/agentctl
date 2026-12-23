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


if __name__ == "__main__":
    unittest.main()
