"""THE E2E STORE'S PORT (2026-12-06, RedGateTest: `Address already in use`, then 60 s of nothing): free_port() releases the
port it read, so a scenario running beside another can find it taken when its store binds. The world must take another
port at once, and must never mistake the other server (which answers a connect) for its own store."""
import os
import socket
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "e2e"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_agentctl import A  # noqa: E402,F401 (the harness: HOME, PATH)
from patience import Patience, SpawnSlowdown  # noqa: E402
import e2e_harness  # noqa: E402

STORE_STUB = """#!/usr/bin/env python3
import socket, sys, time
host, port = sys.argv[sys.argv.index("--listen") + 1].rsplit(":", 1)
s = socket.socket()
s.bind((host, int(port)))
s.listen()
print(f'store: serving on {host}:{port}', file=sys.stderr, flush=True)
time.sleep(60)
"""


def world_with_store_stub(root, port):
    """A World that was never built, whose store is a stub binding --listen's port: only start_store is under test."""
    stub = os.path.join(root, "agentctl-stub")
    with open(stub, "w") as f:
        f.write(STORE_STUB)
    os.chmod(stub, 0o755)
    w = e2e_harness.World.__new__(e2e_harness.World)
    w.root, w.server_tool, w.procs, w.logs, w.port = root, stub, [], root, port
    w.store_url = f"http://127.0.0.1:{port}"
    w.server_env = lambda: dict(os.environ)
    w.patience = lambda bound: Patience(bound, slowdown=SpawnSlowdown())
    w.diagnosis = lambda: "diagnosis"
    return w


class StorePortTest(unittest.TestCase):
    def test_a_port_another_scenario_took_is_replaced_not_waited_on(self):
        with tempfile.TemporaryDirectory() as root, socket.socket() as holder:
            holder.bind(("127.0.0.1", 0))
            holder.listen()  # the other scenario's store: it answers a connect, as the first store of this one would not
            taken = holder.getsockname()[1]
            w = world_with_store_stub(root, taken)
            try:
                w.start_store()
                self.assertNotEqual(w.port, taken)
                self.assertEqual(w.store_url, f"http://127.0.0.1:{w.port}")
                self.assertTrue(w.store.alive())
            finally:
                for p in w.procs:
                    p.stop()

    def test_a_store_that_dies_of_anything_else_fails_at_once_with_its_log(self):
        with tempfile.TemporaryDirectory() as root:
            w = world_with_store_stub(root, e2e_harness.free_port())
            with open(w.server_tool, "w") as f:
                f.write("#!/bin/sh\necho boom >&2\nexit 3\n")
            try:
                with self.assertRaisesRegex(AssertionError, "store serve died:\nboom"):
                    w.start_store()
            finally:
                for p in w.procs:
                    p.stop()


if __name__ == "__main__":
    unittest.main()
