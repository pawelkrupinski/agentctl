"""THE STATUS PAGE'S AGENT READS, plain: the pure functions statusagents splits out of its file and git reads (no fakes), and
the worktreeread leaf over a real temporary tree."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)
from agentctl import statusagents as sa, worktreeread  # noqa: E402

SHA = "a" * 40


class GitDirTest(unittest.TestCase):
    def test_the_git_dir_is_dot_git_or_the_one_its_pointer_names(self):
        self.assertEqual("/w/.git", sa.gitdir_of("/w", None))
        self.assertEqual("/r/.git/worktrees/w", sa.gitdir_of("/w", "gitdir: /r/.git/worktrees/w\n"))
        self.assertEqual("/r/x", sa.gitdir_of("/w", "gitdir: ../r/x"))
        self.assertIsNone(sa.gitdir_of("/w", "garbage"))

    def test_the_common_dir_is_the_git_dir_or_the_one_its_commondir_file_names(self):
        self.assertEqual("/r/.git/worktrees/w", sa.common_dir_of("/r/.git/worktrees/w", None))
        self.assertEqual("/r/.git", sa.common_dir_of("/r/.git/worktrees/w", "../..\n"))

    def test_head_names_a_sha_a_ref_or_nothing(self):
        self.assertEqual((SHA, None), sa.head_target(SHA + "\n"))
        self.assertEqual((None, None), sa.head_target("not a sha\n"))
        self.assertEqual((None, "refs/heads/main"), sa.head_target("ref: refs/heads/main\n"))

    def test_a_packed_ref_is_found_by_its_name(self):
        packed = f"# pack-refs\n{SHA} refs/heads/main\n{'b' * 40} refs/heads/other\n^{'c' * 40}\n"
        self.assertEqual(SHA, sa.packed_ref_sha(packed, "refs/heads/main"))
        self.assertIsNone(sa.packed_ref_sha(packed, "refs/heads/none"))

    def test_a_loose_ref_that_is_empty_names_nothing(self):
        self.assertEqual(SHA, sa.loose_ref_sha(SHA + "\n"))
        self.assertIsNone(sa.loose_ref_sha("\n"))


class GitOutputTest(unittest.TestCase):
    def test_commits_and_files_of_git_log_output(self):
        self.assertEqual([{"sha": "abc", "when": "2 days ago", "subject": "a\x1fb"}], sa.commits_of("abc\x1f2 days ago\x1fa\x1fb\n\n"))
        self.assertEqual(["x", "y"], sa.files_of("x\n\ny\nx\n"))

    def test_the_dirty_files_wait_for_their_ttl_and_the_commits_for_a_moved_head(self):
        fresh = {"head": "h", "commits": [], "dirty_at": 100.0}
        self.assertTrue(sa.worktree_fresh(fresh, "h", 100.0 + sa.STATUS_DIRTY_TTL - 1))
        self.assertFalse(sa.worktree_fresh(fresh, "h", 100.0 + sa.STATUS_DIRTY_TTL))
        self.assertFalse(sa.worktree_fresh(fresh, "other", 101.0))
        self.assertFalse(sa.worktree_fresh(fresh, None, 101.0))
        self.assertFalse(sa.worktree_fresh(None, "h", 101.0))
        self.assertFalse(sa.worktree_fresh({"head": "h", "dirty_at": 100.0}, "h", 101.0))

    def test_a_slow_read_is_shown_from_the_last_one_or_at_a_later_refresh(self):
        last = {"commits": ["c"], "recent_files": ["f"], "dirty": [], "at": 5.0}
        self.assertEqual({"commits": ["c"], "recent_files": ["f"], "dirty": [],
                          "git_stale": "git still reading after 3 s; shown from the read at 12:00:00"},
                         sa.still_reading_view(last, 3.0, "12:00:00"))
        self.assertEqual({"commits": None, "recent_files": None, "dirty": None,
                          "git_stale": "git still reading after 3 s; shown at a later refresh"}, sa.still_reading_view(None, 3.0, ""))

    def test_a_cached_read_shows_its_error_and_a_moved_head(self):
        self.assertEqual({"commits": None, "recent_files": None, "dirty": None, "git_stale": "HEAD moved since the last read"},
                         sa._worktree_view(None, "h"))
        view = sa._worktree_view({"head": "h", "commits": ["c"], "error": "boom"}, "h")
        self.assertEqual(("boom", ["c"]), (view["git_error"], view["commits"]))
        self.assertNotIn("git_stale", view)


class AgentRowTest(unittest.TestCase):
    def test_a_transcript_said_is_kept_while_its_signature_holds(self):
        said = {"/t": ((10, 2.0), ("text", "at"))}
        self.assertEqual(("text", "at"), sa.said_hit(said, "/t", (10, 2.0)))
        self.assertIsNone(sa.said_hit(said, "/t", (11, 2.0)))
        self.assertIsNone(sa.said_hit(said, "/t", None))
        self.assertIsNone(sa.said_hit(said, "/other", (10, 2.0)))

    def test_an_unreadable_transcript_says_nothing_and_is_not_kept(self):
        said = {}
        self.assertEqual((None, None), sa.status_said("/nowhere/t.jsonl", said))
        self.assertEqual({}, said)

    def test_liveness_is_asked_only_for_an_agent_with_a_pid_nobody_told_about(self):
        for a, want in (({"pid": 4}, True), ({"pid": 4, "alive": None}, True), ({"pid": 4, "alive": False}, False),
                        ({"pid": None}, False), ({}, False)):
            self.assertEqual(want, sa.alive_probe_due(a), repr(a))

    def test_an_agent_without_a_worktree_has_the_empty_one(self):
        self.assertEqual("/w", sa.agent_worktree({"worktree": "/w"}))
        self.assertEqual("", sa.agent_worktree({"worktree": None}))
        self.assertEqual("", sa.agent_worktree({}))

    def test_fields_that_read_nothing_are_left_out(self):
        self.assertEqual({"a": [], "b": 0}, sa.present_fields({"a": [], "b": 0, "c": None}))

    def test_agents_not_read_in_time_keep_their_row_with_a_detail_error(self):
        agents = [{"n": 0}, {"n": 1}, {"n": 2, "detail_error": "earlier"}]
        sa.mark_unread(agents, {0}, 7.0)
        self.assertNotIn("detail_error", agents[0])
        self.assertEqual("details not read within 7 s", agents[1]["detail_error"])
        self.assertEqual("earlier", agents[2]["detail_error"])

    def test_agents_are_ordered_lease_holders_first_then_alive_then_newest(self):
        agents = {"a": {"pid": 1, "leases": [], "alive": True, "started": 5.0},
                  "b": {"pid": 2, "leases": [{"renewed_at": 1.0, "acquired_at": 1.0}], "alive": False},
                  "c": {"pid": 3, "leases": [], "alive": True, "started": 9.0},
                  "d": {"pid": 4, "leases": [], "alive": False, "started": 99.0}}
        self.assertEqual([2, 3, 1, 4], [a["pid"] for a in sa.ordered_agents(agents)])


class WorktreeReadTest(unittest.TestCase):
    def test_the_leaf_reads_a_real_tree(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f")
            with open(path, "w") as f:
                f.write("text")
            self.assertEqual("text", worktreeread.read_text(path))
            self.assertEqual("text", worktreeread.read_text_if_file(path))
            self.assertIsNone(worktreeread.read_text_if_file(os.path.join(d, "none")))
            self.assertEqual("text", worktreeread.read_first_text([os.path.join(d, "none"), path]))
            self.assertIsNone(worktreeread.read_first_text([os.path.join(d, "none")]))
            self.assertTrue(worktreeread.worktree_dir_exists(d))
            self.assertFalse(worktreeread.worktree_dir_exists(path))
            self.assertFalse(worktreeread.worktree_dir_exists(None))
            self.assertEqual(4, worktreeread.file_signature(path)[0])
            self.assertIsNone(worktreeread.file_signature(os.path.join(d, "none")))
            self.assertIsNone(worktreeread.file_signature(None))

    def test_a_clock_time_is_hours_minutes_seconds(self):
        self.assertRegex(worktreeread.local_clock_time(0.0), r"^\d\d:\d\d:\d\d$")


if __name__ == "__main__":
    unittest.main()
