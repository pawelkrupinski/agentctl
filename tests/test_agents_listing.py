"""THE SHARED `claude agents` LISTING (2027-01-02): each read costs ~0.8 CPU-s (a node start) and every fixer wrapper
asked every 5 s. A listing is kept for AGENTCTL_AGENTS_CACHE_TTL s and shared by every process; only a POLL of a session
the kept listing shows WORKING trusts it -- every other answer, and every decision (bg_session), is read fresh."""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)

from agentctl import agentslisting as L  # noqa: E402
from agentctl import fixersession as F  # noqa: E402
from agentctl.fixerknobs import knob_agents_cache_ttl  # noqa: E402

WORKING, OTHER = "aaaa1111", "bbbb2222"


class AgentsListingTest(unittest.TestCase):
    def setUp(self):
        self.reads = 0
        self.rows = [{"id": WORKING, "state": "working"}]
        patcher = mock.patch.object(F, "run_process", self.claude_agents)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: os.path.exists(L.agents_cache_path()) and os.unlink(L.agents_cache_path()))

    def claude_agents(self, argv, **kw):
        self.reads += 1
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.rows), "")

    def test_polls_of_a_working_session_share_one_listing(self):
        for _ in range(3):
            self.assertEqual(F.bg_session_polled("claude", WORKING)["state"], "working")
        self.assertEqual(self.reads, 1)

    def test_a_decision_reads_the_listing_fresh(self):
        F.bg_session_polled("claude", WORKING)
        self.rows = [{"id": WORKING, "state": "stopped"}]
        self.assertEqual(F.bg_session("claude", WORKING)["state"], "stopped")
        self.assertEqual(F.bg_session_polled("claude", WORKING)["state"], "stopped")

    def test_a_poll_takes_no_end_and_no_absence_from_a_kept_listing(self):
        self.rows = [{"id": WORKING, "state": "done"}]
        F.bg_rows("claude")
        self.rows = [{"id": WORKING, "state": "working"}, {"id": OTHER, "state": "working"}]
        self.assertEqual(F.bg_session_polled("claude", WORKING)["state"], "working", "resumed since the listing")
        self.rows = []
        F.bg_rows("claude")
        self.rows = [{"id": OTHER, "state": "working"}]
        self.assertEqual(F.bg_session_polled("claude", OTHER)["state"], "working", "launched since the listing")

    def test_an_old_listing_and_another_cli_or_config_are_read_again(self):
        F.bg_session_polled("claude", WORKING)
        old = os.path.getmtime(L.agents_cache_path()) - knob_agents_cache_ttl() - 1
        os.utime(L.agents_cache_path(), (old, old))
        F.bg_session_polled("claude", WORKING)
        F.bg_session_polled("other-claude", WORKING)
        with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR="/elsewhere"):
            F.bg_session_polled("other-claude", WORKING)
        self.assertEqual(self.reads, 4)

    def test_a_zero_ttl_keeps_nothing(self):
        with mock.patch.dict(os.environ, AGENTCTL_AGENTS_CACHE_TTL="0"):
            F.bg_session_polled("claude", WORKING)
            F.bg_session_polled("claude", WORKING)
        self.assertEqual(self.reads, 2)


if __name__ == "__main__":
    unittest.main()
