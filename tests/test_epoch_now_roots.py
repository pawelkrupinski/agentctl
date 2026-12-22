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


# THE WALL STAYS FOR THE REAL WORLD (the owner, 2026-12-22: ac-state-8 moved 25 reads to `clock.wall_epoch()`, a bare
# time.time() this guard did not watch). wall_epoch()'s docstring limits it to what the real world stamps or paces: a
# comparison with a file's mtime or a git time, a bounded wait in real time, the governor's cross-process order. A domain
# stamp or TTL (a record's "at", a memo's age, an ask's time) takes the store's or command's clock, or a passed `now`,
# read once per unit. (file, function) -> the real-world reason it reads the wall.
WALL_ROOTS = {
    ("lib/agentctl/beats.py", "write_beat"): "the heartbeat's stamp is read by another process (beat_age) against its own wall",
    ("lib/agentctl/beats.py", "beat_age"): "same file: another process's stamp against the wall",
    ("lib/agentctl/cleanup.py", "__init__"): "ages git times and file mtimes",
    ("lib/agentctl/coderestart.py", "restart_if_changed"): "the re-exec check is paced by the real clock: the code on disk changes in real time",
    ("lib/agentctl/cpu.py", "machine_busy_cores"): "the CPU tick sample's interval is real seconds between two readings of the OS's counters",
    ("lib/agentctl/fixerkeep.py", "__init__"): "the keeper's lease renewal pacing: real seconds of a real session",
    ("lib/agentctl/fixerkeep.py", "_renew_due"): "same: lease renewals and beats paced in real seconds",
    ("lib/agentctl/fixerkeep.py", "progress_starts"): "a session's stall clock is measured against its transcript's mtime",
    ("lib/agentctl/fixerkeep.py", "renew_clock_starts"): "same lease renewal pacing",
    ("lib/agentctl/fixerlandwatch.py", "fixers_land_watch"): "against git author times",
    ("lib/agentctl/fixerrecords.py", "fixer_records"): "a record file's age by its mtime",
    ("lib/agentctl/fixersessionrun.py", "__init__"): "a real session's elapsed time (claim window, wall limit)",
    ("lib/agentctl/fixersessionrun.py", "start"): "same",
    ("lib/agentctl/fixersessionrun.py", "unclaimed_stop"): "same",
    ("lib/agentctl/fixersessionrun.py", "limit_stop"): "same",
    ("lib/agentctl/fixerturn.py", "_quiet_long_enough"): "against a transcript's mtime",
    ("lib/agentctl/forge.py", "runner_queue"): "the runners page's stamp is another process's wall time",
    ("lib/agentctl/gatepublish.py", "maybe_publish_gate"): "compared with a file's mtime",
    ("lib/agentctl/ghapp.py", "ghapp_token"): "the installation token's expiry is GitHub's wall time",
    ("lib/agentctl/ghtally.py", "<module>"): "the gh-process tally's window starts at the process's real start",
    ("lib/agentctl/ghtally.py", "gh_tally"): "the gh-process tally counts real gh processes over real seconds",
    ("lib/agentctl/gov.py", "gov_admit"): "a real wait for a ticket",
    ("lib/agentctl/goveviction.py", "idle_servers"): "against a sbt server's file mtime",
    ("lib/agentctl/govfits.py", "gov_capacity"): "the governor's cross-process capacity record",
    ("lib/agentctl/govfits.py", "gov_ramp"): "the governor's tickets' admission stamps, ordered across processes",
    ("lib/agentctl/govticket.py", "ticket_record"): "the governor's cross-process ticket order",
    ("lib/agentctl/govtickets.py", "gov_log_end"): "the governor's cross-process admission log",
    ("lib/agentctl/govtickets.py", "gov_tickets"): "against a ticket file's mtime",
    ("lib/agentctl/govusage.py", "gov_record_usage"): "the governor's cross-process usage record",
    ("lib/agentctl/govusage.py", "gov_usage"): "the governor's usage window over its cross-process records",
    ("lib/agentctl/govwait.py", "__init__"): "a bounded real wait for the governor",
    ("lib/agentctl/govwait.py", "check_timeout"): "same",
    ("lib/agentctl/govwait.py", "keep_leases"): "same",
    ("lib/agentctl/govwaiters.py", "gov_waiter_alive"): "against a waiter file's mtime and a real TTL",
    ("lib/agentctl/govwaiters.py", "unreadable_for_now"): "against a waiter file's mtime",
    ("lib/agentctl/inboxwait.py", "inbox_wait"): "a bounded real wait",
    ("lib/agentctl/landertranscript.py", "lander_transcript"): "against transcript mtimes and git times",
    ("lib/agentctl/livestream.py", "_state"): "a transcript's mtime, else the wall",
    ("lib/agentctl/livestream.py", "live_stream"): "a bounded real stream",
    ("lib/agentctl/localbaselineout.py", "write_baseline_out"): "against file mtimes",
    ("lib/agentctl/maintaincache.py", "expire_cache"): "against file mtimes",
    ("lib/agentctl/onmain.py", "fetch_main_when_stale"): "FETCH_HEAD's mtime is the wall's",
    ("lib/agentctl/orphans.py", "orphan_candidates"): "worktree activity is read off file mtimes and git times",
    ("lib/agentctl/orphanwork.py", "_idle"): "a file's mtime is real time, never the injected clock's",
    ("lib/agentctl/prepushsweep.py", "sweep_dead_prepush_trees"): "the trees' ages are directory mtimes",
    ("lib/agentctl/procwatch.py", "inv_wt"): "against directory mtimes",
    ("lib/agentctl/redauthors.py", "red_authors"): "against git times and mtimes",
    ("lib/agentctl/redunkicked.py", "unkicked_unit"): "against a commit time",
    ("lib/agentctl/sbtcacheupkeep.py", "sbt_cache_upkeep_line"): "the cache's files age by their mtimes",
    ("lib/agentctl/sessionpaths.py", "session_transcripts"): "against transcript mtimes",
    ("lib/agentctl/testtmp.py", "sweep_test_temp"): "against directory mtimes",
    ("lib/agentctl/treereview.py", "in_use"): "against a git dir's activity time",
    ("lib/agentctl/waitloop.py", "__init__"): "a bounded real wait on real processes",
    ("lib/agentctl/waitloop.py", "pause"): "same",
    ("lib/agentctl/waitloop.py", "poll_owned"): "same",
    ("lib/agentctl/waitloop.py", "run"): "same",
    ("lib/agentctl/watchdogkick.py", "kick_processor"): "a bounded real wait",
    ("lib/agentctl/worktreefree.py", "free_worktree"): "a bounded real wait",
}
# DOMAIN stamps that still read the wall because no clock reaches them yet (each a follow-up lane: the row goes when its
# callers pass `now`). Listed apart from WALL_ROOTS so the real-world list stays honest; it only shrinks.
WALL_PENDING = {
    ("lib/agentctl/filelog.py", "file_event"): "the offline event log's stamp when a caller gives no `at`: save_entry (waitingdir) and the sbt eviction hold no clock",
    ("lib/agentctl/runsigs.py", "run_sigs"): "the unread-log backoff's `t` when no `now_` is passed: 6 red readers (gateexplain, redepisode, redopen, redrununits, runnercapacity, runsigs) hold no clock",
    ("lib/agentctl/storetoken.py", "token_missing"): "the missing-token summary cadence: fetch_token's callers hold no clock",
}


def ambient_reads(roots: dict[tuple[str, str], str], scanned: list[str] = SCANNED, base: str = ROOT_DIR,
                  name: str = "epoch_now") -> list[str]:
    """`file:line: function` of every use of `name` (epoch_now or wall_epoch: a call or a reference) outside `roots`."""
    found: list[str] = []
    for top in scanned:
        for dirpath, _dirs, files in os.walk(top):
            for file_name in sorted(files):
                if not file_name.endswith(".py"):
                    continue
                path = os.path.join(dirpath, file_name)
                rel = os.path.relpath(path, base)
                tree = ast.parse(open(path).read())
                found += _uses(tree, rel, roots, name)
    return found


def _uses(tree: ast.AST, rel: str, roots: dict[tuple[str, str], str], name: str) -> list[str]:
    out: list[str] = []

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        used = (isinstance(node, ast.Name) and node.id == name) or (isinstance(node, ast.Attribute) and node.attr == name)
        if used and (rel, function or "<module>") not in roots and (rel, function) not in roots:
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

    def test_no_wall_read_outside_the_real_world_list(self):
        reads = ambient_reads({**WALL_ROOTS, **WALL_PENDING}, name="wall_epoch")
        self.assertEqual(reads, [], "a domain stamp or TTL takes the store's or command's clock (read once, passed down); "
                                    "only a real-world comparison (a file's mtime, a git time, a real wait, the governor's "
                                    "cross-process order) reads the wall, with its reason in WALL_ROOTS")

    def test_every_wall_root_still_reads_the_wall(self):
        seen = {(r.split(":")[0], r.split(": ")[1]) for r in ambient_reads({}, name="wall_epoch")}
        for key in {**WALL_ROOTS, **WALL_PENDING}:
            self.assertIn(key, seen, f"{key} no longer reads the wall: take its row down")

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
