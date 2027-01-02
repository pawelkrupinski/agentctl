"""THE INBOX WAITER'S CACHE (2027-01-02): `inbox wait` reads the inbox's entries again only when its directory's stamp
moved; a look for the silences alone filters the entries it has (each full read of ~20k entries cost ~0.9 CPU-s,
every 30 s, per waiter)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)

from agentctl.inboxwait import InboxCache  # noqa: E402


class InboxCacheTest(unittest.TestCase):
    def test_the_entries_are_read_again_only_when_the_stamp_moves(self):
        reads = []

        def read():
            reads.append(1)
            return [{"id": str(len(reads))}]

        cache = InboxCache(read)
        self.assertEqual(cache.at((1, 0)), [{"id": "1"}])
        self.assertEqual(cache.at((1, 0)), [{"id": "1"}], "the same stamp: the entries it has")
        self.assertEqual(len(reads), 1)
        self.assertEqual(cache.at((2, 0)), [{"id": "2"}], "a new entry or an ack moved the stamp: read again")


if __name__ == "__main__":
    unittest.main()
