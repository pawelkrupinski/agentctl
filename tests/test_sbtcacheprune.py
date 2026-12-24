"""The sbt build cache's bounded prune (2026-12-15: 186 GB, nothing evicted it, WD fired): the pure decision, the disk
adapter against a temp directory, the in-memory fake's guard, and the upkeep's wiring."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (the harness: HOME, PATH, git config; puts lib on the path)
from agentctl.sbtcacheprune import CacheEntry, InMemorySbtCacheFiles, is_in_cache, plan_prune, prune_sbt_cache  # noqa: E402
from agentctl.sbtcachefiles import DiskSbtCacheFiles  # noqa: E402
from agentctl.sbtcacheupkeep import disk_sbt_caches, prune_sbt_cache_lines  # noqa: E402

DAY = 86400
NOW = 100 * DAY
GB = 10 ** 9


def entry(name: str, age_days: float, size: int = 1) -> CacheEntry:
    return CacheEntry(name, size, NOW - age_days * DAY)


class PlanPruneTest(unittest.TestCase):
    def test_an_empty_cache_plans_nothing(self):
        self.assertEqual(plan_prune([], NOW, 14, 60 * GB), [])

    def test_age_only_drops_what_is_older_than_the_bound(self):
        got = plan_prune([entry("old", 20), entry("new", 1)], NOW, 14, 60 * GB)
        self.assertEqual(got, ["old"])

    def test_an_entry_exactly_at_the_bound_stays_and_one_second_older_goes(self):
        at = entry("at", 14)
        older = CacheEntry("older", 1, NOW - 14 * DAY - 1)
        self.assertEqual(plan_prune([at, older], NOW, 14, 60 * GB), ["older"])

    def test_size_only_evicts_the_oldest_first_until_within_the_cap(self):
        entries = [entry("a", 3, 40), entry("b", 2, 40), entry("c", 1, 40)]
        self.assertEqual(plan_prune(entries, NOW, 14, 80), ["a"])
        self.assertEqual(plan_prune(entries, NOW, 14, 40), ["a", "b"])
        self.assertEqual(plan_prune(entries, NOW, 14, 120), [])

    def test_both_bounds_the_old_go_first_and_count_toward_the_size(self):
        entries = [entry("ancient", 30, 100), entry("a", 3, 40), entry("b", 2, 40), entry("c", 1, 40)]
        self.assertEqual(plan_prune(entries, NOW, 14, 80), ["ancient", "a"])  # the kept 120 bytes are over 80 by 40


class GuardTest(unittest.TestCase):
    def test_a_path_outside_the_cache_trees_is_refused_by_the_fake_and_by_the_prune(self):
        root = "/cache/v2"
        outside = {"/etc/passwd": (1, 0.0), "/cache/v2/other/x": (1, 0.0), "/cache/v2/cas/../../etc/x": (1, 0.0),
                   "/cache/v2/cas/aa/blob": (5, 0.0)}
        files = InMemorySbtCacheFiles(root, outside)
        self.assertFalse(files.delete("/etc/passwd"))
        self.assertFalse(files.delete("/cache/v2/cas/../../etc/x"))
        self.assertFalse(is_in_cache(root, "/cache/v2/cas"))  # a tree itself is no file of it

        class Listing(InMemorySbtCacheFiles):  # a listing that wrongly names an outside file as ancient
            def entries(self):
                return [CacheEntry(p, s, m) for p, (s, m) in self.files.items()]
        wrong = Listing(root, outside)
        result = prune_sbt_cache(wrong, NOW, 14, 60 * GB)
        self.assertEqual((result.deleted, result.freed_bytes), (1, 5))
        self.assertEqual(sorted(result.refused), ["/cache/v2/cas/../../etc/x", "/cache/v2/other/x", "/etc/passwd"])
        self.assertIn("/etc/passwd", wrong.files)


class DiskAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agentctl-t-sbtcache-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.root = os.path.join(self.tmp, "v2")

    def write(self, rel: str, size: int, age_days: float) -> str:
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"x" * size)
        os.utime(path, (NOW - age_days * DAY, NOW - age_days * DAY))
        return path

    def test_it_prunes_cas_and_ac_and_nothing_beside_them(self):
        old_blob, new_blob = self.write("cas/ab/old", 10, 20), self.write("cas/cd/new", 10, 1)
        old_ac, new_ac = self.write("ac/old", 1, 20), self.write("ac/new", 1, 1)
        beside = self.write("other/old", 10, 99)
        outside = os.path.join(self.tmp, "outside")
        with open(outside, "w") as f:
            f.write("keep")
        os.symlink(outside, os.path.join(self.root, "cas", "link"))
        result = prune_sbt_cache(DiskSbtCacheFiles(self.root), NOW, 14, 60 * GB)
        self.assertEqual((result.deleted, result.freed_bytes, result.refused), (2, 11, ()))
        self.assertEqual([os.path.exists(p) for p in (old_blob, new_blob, old_ac, new_ac, beside, outside)],
                         [False, True, False, True, True, True])

    def test_delete_refuses_a_path_outside_the_cache_and_a_symlinked_directory_out_of_it(self):
        outside_dir = os.path.join(self.tmp, "elsewhere")
        os.makedirs(outside_dir)
        victim = os.path.join(outside_dir, "file")
        with open(victim, "w") as f:
            f.write("keep")
        self.write("cas/x", 1, 1)
        os.symlink(outside_dir, os.path.join(self.root, "cas", "escape"))
        files = DiskSbtCacheFiles(self.root)
        self.assertFalse(files.delete(victim))
        self.assertFalse(files.delete(os.path.join(self.root, "cas", "escape", "file")))
        self.assertTrue(os.path.exists(victim))

    def test_a_missing_cache_lists_nothing(self):
        self.assertEqual(DiskSbtCacheFiles(os.path.join(self.tmp, "none")).entries(), [])


class UpkeepWiringTest(unittest.TestCase):
    def test_the_upkeep_line_says_what_the_prune_freed(self):
        files = InMemorySbtCacheFiles("/c/v2", {"/c/v2/cas/a/old": (2 * GB, NOW - 20 * DAY), "/c/v2/cas/a/new": (GB, NOW - DAY)})
        self.assertEqual(prune_sbt_cache_lines([files], NOW), ["sbt cache /c/v2: pruned 1 file(s), 2.00 GB freed (bounds 14 days, 60 GB)"])
        self.assertEqual(list(files.files), ["/c/v2/cas/a/new"])
        self.assertEqual(prune_sbt_cache_lines([files], NOW), ["sbt cache /c/v2: within its bounds (14 days, 60 GB)"])

    def test_every_cache_is_pruned_to_the_same_bounds_on_its_own(self):
        mine = InMemorySbtCacheFiles("/c/v2", {"/c/v2/cas/a/old": (1, NOW - 20 * DAY), "/c/v2/cas/a/new": (1, NOW - DAY)})
        theirs = InMemorySbtCacheFiles("/b/sbt", {"/b/sbt/ac/old": (GB, NOW - 15 * DAY), "/b/sbt/cas/x/new": (GB, NOW - DAY)})
        lines = prune_sbt_cache_lines([mine, theirs], NOW)
        self.assertEqual([list(mine.files), list(theirs.files)], [["/c/v2/cas/a/new"], ["/b/sbt/cas/x/new"]])
        self.assertEqual(lines, ["sbt cache /c/v2: pruned 1 file(s), 0.00 GB freed (bounds 14 days, 60 GB)",
                                 "sbt cache /b/sbt: pruned 1 file(s), 1.00 GB freed (bounds 14 days, 60 GB)"])

    def test_the_default_caches_are_the_users_and_bitcashiers_on_the_no_log_volume(self):
        saved = os.environ.pop("AGENTCTL_SBT_CACHE_PATHS", None)
        try:
            roots = [c.root for c in disk_sbt_caches()]
        finally:
            if saved is not None:
                os.environ["AGENTCTL_SBT_CACHE_PATHS"] = saved
        self.assertEqual(roots, [os.path.realpath(os.path.expanduser("~/Library/Caches/sbt/v2")),
                                 os.path.realpath("/Volumes/kinowo-cache/bitcashier/cache/sbt")])

    def test_the_knob_names_the_caches_colon_separated(self):
        os.environ["AGENTCTL_SBT_CACHE_PATHS"] = "/one:/two"
        try:
            self.assertEqual([c.root for c in disk_sbt_caches()], ["/one", "/two"])
        finally:
            del os.environ["AGENTCTL_SBT_CACHE_PATHS"]

    def test_run_upkeep_prunes_the_caches_it_is_given(self):
        from fake_runner import FakeRunner
        A.wire_runner(FakeRunner(run=lambda argv, **k: A.subprocess.CompletedProcess(argv, 0, "", "")))
        files = InMemorySbtCacheFiles("/c/v2", {"/c/v2/ac/old": (1, 0.0)})
        saved = A.fixer_records, A.red_active
        A.fixer_records, A.red_active = (lambda: []), (lambda st: {})
        try:
            lines = A.run_upkeep(A.CurrentStore(A.process_store, A.epoch_now), sbt_cache=lambda: [files])
        finally:
            A.fixer_records, A.red_active = saved
        self.assertIn("sbt cache /c/v2: pruned 1 file(s), 0.00 GB freed (bounds 14 days, 60 GB)", lines)
        self.assertEqual(files.files, {})


if __name__ == "__main__":
    unittest.main()
