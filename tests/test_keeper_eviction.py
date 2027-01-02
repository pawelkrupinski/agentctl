"""GENERIC KEEPER EVICTION (2027-01-02): the governor evicted only movies' sbt servers (scripts/sbt-warm). Any project
now registers a kept server in the keeper directory (agentctl.toml `keeper_dir`) and names its stop command in P.stop;
a server without one is still stopped by its checkout's `scripts/sbt-warm --stop --root`."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)
from harness import case_context  # noqa: E402

KEYS = ("AGENTCTL_GOV_DIR", "AGENTCTL_KEEPER_DIR", "KINOWO_SBT_WARM_STATE")


class KeeperEvictionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        saved = {k: os.environ.get(k) for k in KEYS}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in saved.items()])
        self.keepers = os.path.join(self.d, "keepers")
        os.makedirs(self.keepers)
        os.environ.update(AGENTCTL_GOV_DIR=os.path.join(self.d, "gov"), AGENTCTL_KEEPER_DIR=self.keepers,
                          KINOWO_SBT_WARM_STATE=os.path.join(self.d, "sbt-warm"))

    def keeper(self, name, stop_lines):
        """A fake kept server unused 15 min: a checkout, a live process, and the P.* files naming them."""
        root = os.path.join(self.d, name)
        os.makedirs(root)
        server = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        stop = os.path.join(root, "stop.sh")
        with open(stop, "w") as f:
            f.write(f'#!/bin/sh\necho "$PWD|$*" >> {self.d}/stops-{name}\nkill {server.pid}\n')
        os.chmod(stop, 0o755)
        prefix = os.path.join(self.keepers, name)
        files = {".root": root + "\n", ".pid": f"{server.pid}\n", ".used": ""}
        if stop_lines is not None:
            files[".stop"] = stop_lines
        for ext, body in files.items():
            with open(prefix + ext, "w") as f:
                f.write(body)
        os.utime(prefix + ".used", (time.time() - 900, time.time() - 900))
        return os.path.realpath(root), root, server

    def evict(self):
        return A.gov_evict("room for a test", case_context().clock.time())

    def log(self):
        with open(os.path.join(A.gov_dir(), "gov.log")) as f:
            return f.read()

    def test_a_kept_server_is_stopped_by_the_command_its_stop_file_names(self):
        real, root, server = self.keeper("gradle", "./stop.sh\n--daemon\ntwo words\n")
        self.assertEqual(self.evict(), root)
        with open(f"{self.d}/stops-gradle") as f:
            self.assertEqual(f.read(), f"{real}|--daemon two words\n")
        server.wait(timeout=30)
        self.assertIn(f"evicted the idle kept server of {root}", self.log())

    def test_a_failing_or_unrunnable_stop_is_no_eviction_and_is_logged(self):
        _real, failing, server = self.keeper("failing", "/usr/bin/false\n")
        self.keeper("missing", "/nowhere/stop\n")
        self.keeper("empty", "\n")
        self.assertIsNone(self.evict())
        self.assertIsNone(server.poll())
        log = self.log()
        self.assertIn(f"evict {failing}: failing.stop failed (exit 1)", log)
        self.assertIn("missing.stop could not run", log)
        self.assertIn("empty.stop names no command", log)
        self.assertNotIn("evicted the idle", log)

    def test_without_a_stop_file_and_without_sbt_warm_nothing_is_run(self):
        self.keeper("bare", None)
        self.assertIsNone(self.evict())
        self.assertEqual([r for _i, r, _p in A.idle_servers() if "bare" in r], [os.path.join(self.d, "bare")])


if __name__ == "__main__":
    unittest.main()
