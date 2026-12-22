"""THE AMBIENT CLOCK STAYS AT ITS ROOTS (the owner, 2026-12-22: "0 epoch_now() calls outside the composition root and
clock.py"). `epoch_now()` reads the process clock that cli wired (a module-global service locator): a unit of work
reads the clock ONCE at its entry (the store's clock, the Clock cli hands a command, a tick's `now`) and passes the value
down. A new call outside the ROOTS below fails, and so does a new reference to the function (a callback passed as
`epoch_now`)."""
import ast
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401  (the harness: HOME, PATH, git config)

ROOT_DIR = os.path.dirname(HERE)
SCANNED = [os.path.join(ROOT_DIR, "lib", "agentctl"), os.path.join(ROOT_DIR, "devtools"), os.path.join(ROOT_DIR, "quality")]
# (file, function) -> why it may read the process clock. The composition root (cli.py, cliprocess.py) wires the clock
# (wire_clock) and passes `clock.time` down: it never calls epoch_now(). clock.py defines it. Every other row is a
# PENDING ROOT: an ambient read whose unit of work has no clock to take yet; the row goes when its owner does (a test
# that fakes the time by wiring the clock, or an owned-state object, pins each one today).
ROOTS = {
    ("lib/agentctl/clock.py", "epoch_now"): "the definition: the process's clock read",
    ("lib/agentctl/timefmt.py", "now"): "the ambient stamp ts()/now(), read by ~120 call sites that stamp record texts",
    ("lib/agentctl/govstats.py", "_admit_waits"): "the gov stats' day cutoff: gov_stats_cmd's handler table holds no clock",
    ("lib/agentctl/ids.py", "stamp"): "the id/file-name stamp: 7 callers (changequeue, clonefiles, jvmreap, lander, landjoin, landsubmit, serverclone) hold no clock",
    ("lib/agentctl/pressure.py", "pressure_reading"): "the memory/swap sample window: its callers (gov_machine, pressure_report) take the machine, not a clock",
    ("lib/agentctl/gating.py", "read_registry_api"): "the module-level registry cache's TTL (_gating_rows): an owned-state lane moves the cache, then the clock goes in",
    ("lib/agentctl/gating.py", "api_workflow_names"): "same cache (_gating_rows)",
    ("lib/agentctl/hostsleep.py", "intervals"): "SleepLog's kept-minute TTL: SleepLog is built without a clock at the Context and the harness",
    ("lib/agentctl/onmain.py", "_git_contains"): "MainLooks' fetch throttle: MainLooks (a frozen dict holder on Caches) holds no clock",
    ("lib/agentctl/onmain.py", "_api_contains"): "MainLooks' compare cache TTL: same",
    ("lib/agentctl/workflowdispatch.py", "post_dispatch"): "the dispatch dedupe window: 6 red-tick callers of red_verify_dispatch hold t but not as an argument",
    ("lib/agentctl/dispatchrecords.py", "record_dispatch"): "the dispatch record's epoch: runowners' matchers hold no clock",
    ("lib/agentctl/dispatchrecords.py", "dispatch_stamp"): "same records (runowners)",
    ("lib/agentctl/dispatchrecords.py", "unmatched_lately"): "same records (runowners)",
}


def ambient_reads(roots: dict[tuple[str, str], str], scanned: list[str] = SCANNED, base: str = ROOT_DIR) -> list[str]:
    """`file:line: function` of every use of epoch_now (a call or a reference) outside `roots`."""
    found: list[str] = []
    for top in scanned:
        for dirpath, _dirs, files in os.walk(top):
            for name in sorted(files):
                if not name.endswith(".py"):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, base)
                tree = ast.parse(open(path).read())
                found += _uses(tree, rel, roots)
    return found


def _uses(tree: ast.AST, rel: str, roots: dict[tuple[str, str], str]) -> list[str]:
    out: list[str] = []

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, ast.Name) and node.id == "epoch_now" and (rel, function) not in roots:
            out.append(f"{rel}:{node.lineno}: {function or '<module>'}")
        if isinstance(node, ast.Attribute) and node.attr == "epoch_now" and (rel, function) not in roots:
            out.append(f"{rel}:{node.lineno}: {function or '<module>'}")
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, "")
    return out


class EpochNowRootsTest(unittest.TestCase):
    def test_no_ambient_clock_read_outside_the_roots(self):
        reads = ambient_reads(ROOTS)
        self.assertEqual(reads, [], "read the clock once at the unit's entry (store.clock(), the command's Clock) and pass "
                                    "the value down; a new root needs a reason in ROOTS")

    def test_every_root_still_reads_the_clock(self):
        """A root nothing needs any more is removed: each one holds a call today."""
        calls = {(f, fn) for f, fn in ROOTS if f != "lib/agentctl/clock.py"}
        seen = set(ambient_reads({}))
        for f, fn in calls:
            self.assertTrue(any(s.startswith(f + ":") and s.endswith(": " + fn) for s in seen), f"{f}:{fn} no longer reads it")

    def test_the_guard_sees_a_call_a_reference_and_a_root(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "lib"))
            open(os.path.join(d, "lib", "x.py"), "w").write(
                "from agentctl.clock import epoch_now\n\ndef a():\n    return epoch_now()\n\n"
                "def b():\n    return sorted([], key=epoch_now)\n\ndef c():\n    return epoch_now()\n")
            reads = ambient_reads({("lib/x.py", "c"): "test root"}, [os.path.join(d, "lib")], d)
            self.assertEqual([r.split(": ")[1] for r in reads], ["a", "b"],
                             "the call in a and the reference in b are found; c is a root")


if __name__ == "__main__":
    unittest.main()
