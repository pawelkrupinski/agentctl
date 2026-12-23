"""BOUNDED STORE READS (2026-12-23). The laptop reaches ci-runner's store through ONE ssh tunnel of 44-70 KB/s that night; every
call shares its connection, so one whole-kind read (`items("change")`: 3838 items, 19.9 MB; `items("red")`: 5.1 MB; the whole event feed
from 0: ~130 MB) held every small call behind it past its 5 s timeout and the store looked unreachable. A read is bounded:
the store filters it (`items(typ, states)`, `items_where`: a window, a worktree, a head, an id part; `open_items`; an event
cursor; `item_events`), never the whole kind.

THE GUARD: every `X.items(<kind>)` with no state filter and every `X.events(after=0 ...)` / `X.events()` in lib/agentctl is counted per
module and held to ALLOWED, which only falls: a new whole-kind read fails, and so does a count left above what the module holds
(lower it). A read that stays lists why (a rare command, a read on the server's own database, a fallback for an older store)."""
import ast, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401  (the harness)

LIB = os.path.join(os.path.dirname(HERE), "lib", "agentctl")

ALLOWED = {
    "timelinecmd.py": (4, "`timeline` / `drift` reports: a rare command the owner runs, the whole history is its subject"),
    "queuecmd.py": (1, "`queue analyze`: a rare report over every change"),
    "checkanalyze.py": (1, "`analyze`: the closed drift reds of the whole history, a rare report"),
    "eventreader.py": (1, "the fallback of a store before change_check_runs (API 3), asked once per `analyze`"),
    "waitingdir.py": (1, "ChangeRecords.every: the server's OWN database (store needs no token: no tunnel), for the callers that need every record"),
    "stats.py": (2, "the reconciler's stats step: on ci-runner's own database (no tunnel); its feed fallback is for a store without item_events"),
}


def whole_kind_reads(path: str) -> int:
    """How many calls of this source read a whole kind or the whole feed: `.items(x)` with one argument (dict.items() has none)
    and `.events(...)` from cursor 0 (no `after`, or `after=0`)."""
    count = 0
    for n in ast.walk(ast.parse(open(path).read())):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)):
            continue
        if n.func.attr == "items" and len(n.args) == 1 and not n.keywords:
            count += 1
        elif n.func.attr == "events" and not n.args:
            after = next((k.value for k in n.keywords if k.arg == "after"), None)
            count += after is None or (isinstance(after, ast.Constant) and after.value == 0)
    return count


class BoundedStoreReadsTest(unittest.TestCase):
    def test_no_module_reads_a_whole_kind_beyond_its_allowance(self):
        found = {f: whole_kind_reads(os.path.join(LIB, f)) for f in sorted(os.listdir(LIB)) if f.endswith(".py")}
        found = {f: n for f, n in found.items() if n}
        over = {f: n for f, n in found.items() if n > ALLOWED.get(f, (0, ""))[0]}
        self.assertEqual(over, {}, "a whole-kind read of the store: filter it (open_items, find_items, a cursor) or list it, with why, in ALLOWED")
        stale = {f: (found.get(f, 0), a[0]) for f, a in ALLOWED.items() if found.get(f, 0) < a[0]}
        self.assertEqual(stale, {}, "ALLOWED holds more than the module reads (found, allowed): lower it")

    def test_the_guard_sees_a_whole_kind_read(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
            f.write('def a(st):\n    st.items("change")\n    st.items("change", ["queued"])\n    st.events(after=0, limit=9)\n'
                    '    st.events(after=5)\n    {}.items()\n')
        try:
            self.assertEqual(whole_kind_reads(f.name), 2)
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
