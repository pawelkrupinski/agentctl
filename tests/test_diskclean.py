"""The laptop's disk cleanup (2026-12-24: 46 GB free of 1.8 TB, WD firing after every upkeep): the tables, the pure
decisions, the in-memory fake's guard, the disk adapter against a temp directory, and the upkeep's step."""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (the harness: HOME, PATH, git config; puts lib on the path)
from agentctl.clock import Stopwatch  # noqa: E402
from agentctl.diskclean import (DAY, NOT_FOUND, AgeRule, CommandReply, CommandRule, Entry, Host, InMemoryDisk,  # noqa: E402
                                age_rule_line, age_rules, command_line, command_rules, due_commands, is_child, plan_age_rule)
from agentctl.diskcleanfiles import DiskOnHost, cleaner_env  # noqa: E402
from agentctl.diskcleanupkeep import disk_clean_lines, disk_clean_upkeep_lines  # noqa: E402
from fake_runner import FakeRunner  # noqa: E402

NOW = 1000 * DAY
UID = 501
LAPTOP = Host("darwin", "/Users/u", UID, "/var/folders/x/T")
SESSIONS = "/private/tmp/claude-501/s"


def entry(path: str, age_days: float, size: int = 1, uid: int = UID) -> Entry:
    return Entry(path, size, NOW - age_days * DAY, uid)


def rule_named(host: Host, name: str) -> AgeRule:
    return next(r for r in age_rules(host) if r.name == name)


class TableTest(unittest.TestCase):
    def test_the_laptop_has_both_tables_and_every_other_host_none(self):
        self.assertTrue(age_rules(LAPTOP) and command_rules(LAPTOP))
        linux = Host("linux", "/home/u", UID, "/tmp")
        self.assertEqual((age_rules(linux), command_rules(linux)), ((), ()))

    def test_no_rule_reaches_user_data_a_repository_or_the_claude_home(self):
        home = LAPTOP.home
        never = [f"{home}/Documents", f"{home}/Restore", f"{home}/.claude", f"{home}/projects", f"{home}/bin",
                 f"{home}/bitcashier", f"{home}/Library/Application Support", f"{home}/.cache/kinowo-debt",
                 f"{home}/Library/Caches/Coursier", f"{home}/Library/Caches/ms-playwright"]
        for rule in age_rules(LAPTOP):
            for path in never:
                self.assertFalse(rule.root == path or rule.root.startswith(path + "/"), (rule.name, path))

    def test_the_tables_say_why_for_every_row(self):
        for rule in (*age_rules(LAPTOP), *command_rules(LAPTOP)):
            self.assertGreater(len(rule.why), 15, rule.name)


class PlanTest(unittest.TestCase):
    def test_a_scratchpad_older_than_7_days_goes_and_yesterdays_and_the_kept_one_stay(self):
        rule = rule_named(LAPTOP, "claude-sessions")
        host = Host("darwin", "/Users/u", UID, "/var/folders/x/T", keep=(f"{SESSIONS}/mine",))
        entries = [entry(f"{SESSIONS}/old", 8), entry(f"{SESSIONS}/yesterday", 1), entry(f"{SESSIONS}/mine", 30)]
        self.assertEqual([e.path for e in plan_age_rule(rule, entries, NOW, host)], [f"{SESSIONS}/old"])

    def test_a_derived_data_entry_of_3_days_stays_and_one_of_8_goes(self):
        rule = rule_named(LAPTOP, "xcode-derived-data")
        entries = [entry(f"{rule.root}/Kinowo-a", 3), entry(f"{rule.root}/Kinowo-b", 8)]
        self.assertEqual([e.path for e in plan_age_rule(rule, entries, NOW, LAPTOP)], [f"{rule.root}/Kinowo-b"])

    def test_an_entry_exactly_at_the_bound_stays_and_one_second_older_goes(self):
        rule = rule_named(LAPTOP, "claude-sessions")
        at, older = entry(f"{SESSIONS}/at", 7), Entry(f"{SESSIONS}/older", 1, NOW - 7 * DAY - 1, UID)
        self.assertEqual(plan_age_rule(rule, [at, older], NOW, LAPTOP), [older])

    def test_another_users_entry_a_system_name_a_dot_name_and_a_non_matching_name_stay(self):
        temp, yarn = rule_named(LAPTOP, "user-temp"), rule_named(LAPTOP, "yarn-cache")
        temp_entries = [entry("/var/folders/x/T/foreign", 30, uid=0), entry("/var/folders/x/T/com.apple.x", 30),
                        entry("/var/folders/x/T/.hidden", 30), entry("/var/folders/x/T/tmp.old", 30)]
        self.assertEqual([e.path for e in plan_age_rule(temp, temp_entries, NOW, LAPTOP)], ["/var/folders/x/T/tmp.old"])
        yarn_entries = [entry(f"{yarn.root}/.tmp", 60), entry(f"{yarn.root}/npm-a-1.0", 31), entry(f"{yarn.root}/npm-b-1.0", 29)]
        self.assertEqual([e.path for e in plan_age_rule(yarn, yarn_entries, NOW, LAPTOP)], [f"{yarn.root}/npm-a-1.0"])

    def test_a_path_not_directly_under_the_root_is_never_planned(self):
        rule = rule_named(LAPTOP, "claude-sessions")
        wrong = [entry("/etc/passwd", 30), entry(f"{SESSIONS}/a/deeper", 30), entry(f"{SESSIONS}/../escape", 30), entry(SESSIONS, 30)]
        self.assertEqual(plan_age_rule(rule, wrong, NOW, LAPTOP), [])
        self.assertFalse(is_child(SESSIONS, f"{SESSIONS}/../s/x"))

    def test_a_lane_scratch_idle_4_days_goes_and_one_of_2_days_stays(self):
        rule = rule_named(LAPTOP, "bitcashier-lane-scratch")
        self.assertEqual(rule.root, "/Volumes/kinowo-cache/bitcashier/scratch")
        entries = [entry(f"{rule.root}/shr-langs", 4, 13 * 10 ** 9), entry(f"{rule.root}/bump-0300", 2)]
        self.assertEqual([e.path for e in plan_age_rule(rule, entries, NOW, LAPTOP)], [f"{rule.root}/shr-langs"])


class IdentityCacheRulesTest(unittest.TestCase):
    CACHE = f"{LAPTOP.home}/.cache/kinowo-identity"

    def test_every_countrys_what_if_side_idle_4_days_goes_and_todays_stays(self):
        for cc in ("de", "es", "pl", "uk", "us"):
            rule = rule_named(LAPTOP, f"identity-what-if-sides-{cc}")
            root = f"{self.CACHE}/what-if/{cc}"
            entries = [entry(f"{root}/abc-123-live-mirror1.2-tailx", 4), entry(f"{root}/def-456-live", 0.1)]
            self.assertEqual([e.path for e in plan_age_rule(rule, entries, NOW, LAPTOP)], [f"{root}/abc-123-live-mirror1.2-tailx"])

    def test_a_measure_runs_download_of_15_days_goes_and_the_reuse_index_stays_at_any_age(self):
        rule = rule_named(LAPTOP, "identity-measure-runs")
        root = f"{self.CACHE}/measure"
        entries = [entry(f"{root}/49077985787", 15), entry(f"{root}/49616154291", 9), entry(f"{root}/reuse", 90)]
        self.assertEqual([e.path for e in plan_age_rule(rule, entries, NOW, LAPTOP)], [f"{root}/49077985787"])

    def test_a_half_laid_ref_tree_of_3_days_goes_and_a_whole_tree_is_left_to_the_tree_eviction(self):
        rule = rule_named(LAPTOP, "identity-ref-halves")
        root = f"{self.CACHE}/refs"
        entries = [entry(f"{root}/2cfa.part", 3), entry(f"{root}/504d.part", 1), entry(f"{root}/9bb5", 60)]
        self.assertEqual([e.path for e in plan_age_rule(rule, entries, NOW, LAPTOP)], [f"{root}/2cfa.part"])

    def test_no_rule_reaches_a_recording_a_verdict_an_answer_or_a_pinned_corpus(self):
        kept = [f"{self.CACHE}/{name}" for name in ("recordings", "what-if-verdicts", "what-if-answers", "pinned-corpus", "slice")]
        for rule in age_rules(LAPTOP):
            for path in kept:
                self.assertFalse(rule.root == path or rule.root.startswith(path + "/") or path == rule.root.rstrip("/"),
                                 (rule.name, path))
            self.assertNotEqual(rule.root, self.CACHE, rule.name)


class CleanerTablesTest(unittest.TestCase):
    def test_a_cleaner_is_due_never_run_or_a_day_after_its_last_run(self):
        rules = command_rules(LAPTOP)
        self.assertEqual(due_commands(rules, {}, NOW), list(rules))
        stamps = {r.name: NOW - DAY + 60 for r in rules} | {"brew": NOW - DAY}
        self.assertEqual([r.name for r in due_commands(rules, stamps, NOW)], ["brew"])

    def test_the_lines_say_what_went_and_what_a_cleaner_freed_or_why_it_did_not_run(self):
        rule = rule_named(LAPTOP, "xcode-derived-data")
        self.assertEqual(age_rule_line(rule, [entry("a", 8, 2 * 10 ** 9)], 1),
                         "disk xcode-derived-data: 1 entry older than 7 days, 2.00 GB freed; 1 not removed")
        brew = CommandRule("brew", ("brew", "cleanup"), 24, "x")
        self.assertEqual(command_line(brew, CommandReply(0, ""), 4 * 10 ** 9), "disk brew: brew cleanup: 4.00 GB freed")
        self.assertEqual(command_line(brew, CommandReply(NOT_FOUND, ""), 0), "disk brew: brew not found, skipped")
        self.assertIn("exit 1: boom", command_line(brew, CommandReply(1, "boom"), 0))


class InMemoryDiskTest(unittest.TestCase):
    def test_the_fake_refuses_a_path_outside_the_root_and_frees_what_it_deletes(self):
        disk = InMemoryDisk([entry(f"{SESSIONS}/a", 9, 5), entry("/etc/passwd", 9, 5)], free=10)
        self.assertFalse(disk.delete(SESSIONS, "/etc/passwd"))
        self.assertTrue(disk.delete(SESSIONS, f"{SESSIONS}/a"))
        self.assertEqual((disk.free_bytes(), sorted(disk.files)), (15, ["/etc/passwd"]))


class DiskOnHostTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agentctl-t-diskclean-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.root, self.outside = os.path.join(self.tmp, "root"), os.path.join(self.tmp, "outside")
        os.makedirs(self.outside)
        self.precious = self.write(os.path.join(self.outside, "precious"), 40)

    def write(self, path: str, age_days: float, size: int = 3) -> str:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"x" * size)
        os.utime(path, (NOW - age_days * DAY, NOW - age_days * DAY))
        return path

    def age(self, path: str, age_days: float) -> None:
        os.utime(path, (NOW - age_days * DAY, NOW - age_days * DAY), follow_symlinks=False)

    def test_a_tree_is_judged_by_its_newest_file_and_a_link_is_neither_listed_nor_followed(self):
        old_dir, fresh_dir = os.path.join(self.root, "old"), os.path.join(self.root, "fresh")
        self.write(os.path.join(old_dir, "a"), 10)
        self.write(os.path.join(fresh_dir, "b"), 1)
        os.symlink(self.outside, os.path.join(old_dir, "link-out"))  # a link inside a tree: removed with it, never its target
        os.symlink(self.outside, os.path.join(self.root, "link-top"))  # a link at the top: never listed
        for p, days in ((os.path.join(old_dir, "link-out"), 10), (old_dir, 10), (fresh_dir, 10)):
            self.age(p, days)
        disk = DiskOnHost(A.process_runner(), self.tmp)
        listed = {os.path.basename(e.path): e for e in disk.entries(self.root, NOW - 7 * DAY)}
        self.assertEqual(sorted(listed), ["fresh", "old"])
        self.assertLess(listed["old"].newest_mtime, NOW - 7 * DAY)
        self.assertGreater(listed["fresh"].newest_mtime, NOW - 7 * DAY)
        rule = AgeRule("t", self.root, "*", 7, "a test rule of this temp root")
        host = Host("darwin", self.tmp, os.getuid(), self.tmp)
        planned = plan_age_rule(rule, list(listed.values()), NOW, host)
        self.assertEqual([os.path.basename(e.path) for e in planned], ["old"])
        self.assertTrue(disk.delete(self.root, planned[0].path))
        self.assertFalse(os.path.exists(old_dir))
        self.assertTrue(os.path.exists(fresh_dir) and os.path.exists(self.precious))

    def test_a_deletion_outside_the_root_or_through_a_link_is_refused(self):
        os.makedirs(self.root)
        os.symlink(self.outside, os.path.join(self.root, "link-top"))
        disk = DiskOnHost(A.process_runner(), self.tmp)
        self.assertFalse(disk.delete(self.root, self.precious))
        self.assertFalse(disk.delete(self.root, os.path.join(self.root, "link-top", "precious")))
        self.assertTrue(os.path.exists(self.precious))

    def test_a_cleaner_runs_with_the_laptop_paths_and_homebrew_never_updating(self):
        env = cleaner_env({"PATH": "/usr/bin:/x", "HOME": "/h"})
        self.assertEqual(env["PATH"].split(":")[:3], ["/usr/bin", "/x", "/opt/homebrew/bin"])
        self.assertEqual((env["HOMEBREW_NO_AUTO_UPDATE"], env["HOME"]), ("1", "/h"))


class StepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agentctl-t-diskclean-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.stamps = os.path.join(self.tmp, "disk-clean.json")

    def test_the_step_applies_the_age_rules_runs_the_due_cleaners_and_stamps_them(self):
        disk = InMemoryDisk([entry(f"{SESSIONS}/old", 9, 3 * 10 ** 9), entry(f"{SESSIONS}/new", 1)],
                            cleaner_frees={"brew": 10 ** 9, "nix-collect-garbage": 0, "npm": 0, "pip3": 0})
        lines = disk_clean_lines(disk, LAPTOP, NOW, self.stamps, Stopwatch(60))
        self.assertIn("disk claude-sessions: 1 entry older than 7 days, 3.00 GB freed", lines)
        self.assertIn("disk brew: brew cleanup --prune=all -s: 1.00 GB freed", lines)
        self.assertIn("disk simulators: xcrun not found, skipped", lines)
        self.assertEqual(sorted(disk.files), [f"{SESSIONS}/new"])
        self.assertEqual(A.read_record(self.stamps)["brew"], NOW)
        disk.ran.clear()
        disk_clean_lines(disk, LAPTOP, NOW + 3600, self.stamps, Stopwatch(60))
        self.assertEqual(disk.ran, [], "a cleaner runs at most once a day")

    def test_past_the_budget_no_cleaner_starts_and_none_is_stamped(self):
        disk = InMemoryDisk([], cleaner_frees={"brew": 1})
        lines = disk_clean_lines(disk, LAPTOP, NOW, self.stamps, Stopwatch(0))
        self.assertEqual(disk.ran, [])
        self.assertTrue(any("skipped, the pass's" in x for x in lines))
        self.assertEqual(A.read_record(self.stamps), {})

    def test_another_host_cleans_nothing_and_the_knob_turns_the_step_off(self):
        disk = InMemoryDisk([entry(f"{SESSIONS}/old", 9)], cleaner_frees={"brew": 1})
        self.assertEqual(disk_clean_lines(disk, Host("linux", "/h", UID, "/tmp"), NOW, self.stamps, Stopwatch(60)), [])
        self.assertEqual((disk.ran, len(disk.files)), ([], 1))
        self.assertEqual(disk_clean_upkeep_lines(lambda _runner: disk, A.process_runner()), ["disk cleanup: off ($AGENTCTL_DISK_CLEAN)"])

    def test_run_upkeep_runs_the_step_through_the_disk_it_is_given(self):
        disk = InMemoryDisk([])
        saved = os.environ.get("AGENTCTL_DISK_CLEAN")
        os.environ["AGENTCTL_DISK_CLEAN"] = "on"
        saved_runner = A.process_runner()
        try:
            A.wire_runner(FakeRunner(run=lambda argv, **k: A.subprocess.CompletedProcess(argv, 0, "", "")))
            lines = A.run_upkeep(A.CurrentStore(A.process_store, A.epoch_now), sbt_cache=lambda: [A.InMemorySbtCacheFiles("/c/v2", {})],
                                 docker=lambda _runner: A.FakeDockerRunner(A.DockerReply(0, "", "")), disk=lambda _runner: disk)
        finally:
            A.wire_runner(saved_runner)
            os.environ.pop("AGENTCTL_DISK_CLEAN") if saved is None else os.environ.update(AGENTCTL_DISK_CLEAN=saved)
        expected = len(age_rules(Host(sys.platform, "/h", UID, "/tmp")))
        self.assertEqual(len([x for x in lines if x.startswith("disk ") and "entr" in x]), expected)


if __name__ == "__main__":
    unittest.main()
