"""LAZY IMPORTS FOR SHORT COMMANDS (2027-01-02): the status line and the hooks start agentctl many times a minute, and
cli's imports reach every module (~0.17 CPU-s of each start). On a Python with lazy imports (3.15) a short command
executes only the modules it uses; a long-running one stays eager, or a code update would mix two versions in it."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
import harness  # noqa: E402,F401 (the harness before agentctl)
from agentctl.lazyshort import REGISTRANTS, is_short  # noqa: E402

ROOT = os.path.dirname(HERE)
ENTRY = os.path.join(ROOT, "agentctl")
UNUSED_BY_SHORT = "agentctl.syncprocessor"


DUMP = """import atexit, os, runpy, sys
atexit.register(lambda: print("MODULES", *sys.modules, file=sys.stderr))
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def imported(*args):
    """The modules a run of the entry executed (its sys.modules at exit: a lazy import not used yet is not in it)."""
    r = subprocess.run([sys.executable, "-c", DUMP, ENTRY, *args], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL, cwd=os.environ["HOME"])
    dumped = [line for line in r.stderr.splitlines() if line.startswith("MODULES ")]
    return r.returncode, set(dumped[-1].split()[1:]) if dumped else set()


class ShortCommandTest(unittest.TestCase):
    def test_which_commands_are_short(self):
        short = (["--help"], ["status", "--line"], ["inbox"], ["inbox", "escalated"], ["inbox", "--unread", "--count"],
                 ["checks", "status"], ["gov", "status"])
        long = ([], ["status"], ["status", "--watch"], ["inbox", "wait"], ["gov", "admit"], ["waiting", "run"], ["tick"],
                ["store", "serve"], ["land"], ["--selftest"])
        self.assertEqual([a for a in short if not is_short(a)], [])
        self.assertEqual([a for a in long if is_short(a)], [])

    def test_every_module_registering_a_state_machine_at_import_is_named(self):
        lib = os.path.join(ROOT, "lib", "agentctl")
        registering = set()
        for name in os.listdir(lib):
            if name.endswith(".py"):
                with open(os.path.join(lib, name)) as f:
                    if any(line.startswith("MACHINES[") for line in f):
                        registering.add(name[:-3])
        self.assertEqual(registering - set(REGISTRANTS), set())


@unittest.skipUnless(hasattr(sys, "set_lazy_imports"), "this Python has no lazy imports")
class LazyEntryTest(unittest.TestCase):
    def test_a_short_command_executes_only_what_it_uses(self):
        code, names = imported("checks", "status")
        self.assertEqual(code, 0)
        self.assertNotIn(UNUSED_BY_SHORT, names)
        self.assertEqual({f"agentctl.{m}" for m in REGISTRANTS} - names, set())

    def test_a_long_running_command_is_imported_whole(self):
        _code, names = imported("wait", "--help")
        self.assertIn(UNUSED_BY_SHORT, names)


if __name__ == "__main__":
    unittest.main()
