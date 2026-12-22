"""The state that left module level: each memo or flag belongs to an object a caller holds (the design ratchet's `state` rows)."""
import os, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


STANDING = {"id": "e1", "final": True, "reply": False, "kind": "STALLED", "verdict": "STALLED: x"}


class ConditionGuardTest(unittest.TestCase):
    def test_an_opening_is_one_guards_own(self):
        seen = []
        one, other = A.condition_guarded(seen.append), A.condition_guarded(seen.append)
        with one.opening():
            one(STANDING)
            with self.assertRaises(A.ConditionBypass):
                other(STANDING)
        with self.assertRaises(A.ConditionBypass):
            one(STANDING)
        self.assertEqual(len(seen), 1)

    def test_an_opening_that_raises_still_ends(self):
        guard = A.condition_guarded(lambda rec: rec)
        with self.assertRaises(KeyError):
            with guard.opening():
                raise KeyError("boom")
        self.assertEqual(guard.depth, 0)
        with self.assertRaises(A.ConditionBypass):
            guard(STANDING)

    def test_an_unguarded_inbox_writer_opens_nothing_and_allows_everything(self):
        writer = A.InboxWriter(lambda rec: rec["id"], lambda: 0.0)
        with writer.opening():
            pass
        self.assertEqual(writer.route(STANDING), "e1")


class ConfigAppliedTest(unittest.TestCase):
    def test_the_knobs_a_process_took_from_the_files_name_their_file(self):
        with tempfile.TemporaryDirectory() as d:
            good, torn = os.path.join(d, "a.toml"), os.path.join(d, "b.toml")
            open(good, "w").write("gov_poll = 7\n[red]\nsome_knob = 'x'\n")
            open(torn, "w").write("this is [not toml")
            env = {"AGENTCTL_CONFIG": good, "AGENTCTL_GOV_POLL": "9", "AGENTCTL_CONFIG_SET": "AGENTCTL_RED_SOME_KNOB"}
            with mock.patch.dict(os.environ, env):
                read = A.config_applied()
            self.assertEqual(read.values, {"AGENTCTL_RED_SOME_KNOB": ("x", good)}, "the user's own variable is no config's")
            self.assertEqual(read.errors, [])
            with mock.patch.dict(os.environ, {"AGENTCTL_CONFIG": torn, "AGENTCTL_CONFIG_SET": ""}):
                read = A.config_applied()
            self.assertEqual(read.values, {})
            self.assertEqual(len(read.errors), 1)
            self.assertTrue(read.errors[0].startswith(torn))

    def test_apply_names_only_what_it_set_this_time(self):
        with mock.patch.dict(os.environ, {"AGENTCTL_CONFIG_SET": "", "AGENTCTL_KEPT": "mine"}):
            A.config_apply({"AGENTCTL_KEPT": (1, "f"), "AGENTCTL_NEW_ONE": (2, "f")})
            self.assertEqual(os.environ["AGENTCTL_KEPT"], "mine")
            self.assertEqual(os.environ["AGENTCTL_NEW_ONE"], "2")
            self.assertEqual(os.environ["AGENTCTL_CONFIG_SET"], "AGENTCTL_NEW_ONE")
            os.environ.pop("AGENTCTL_NEW_ONE")


class GovWaiterLivenessTest(unittest.TestCase):
    def test_the_callers_memo_vouches_for_a_pid_for_the_ttl(self):
        alive_at, starts = {}, []
        rec = {"pid": 4242, "start": "s"}
        with mock.patch.object(A.govwaiters, "pid_alive", lambda pid: True), \
                mock.patch.object(A.govwaiters, "waiter_process_alive", lambda pid, start: starts.append(pid) or True), \
                mock.patch.object(A.govwaiters, "wall_epoch", lambda: 1000.0):
            self.assertTrue(A.gov_waiter_alive(rec, alive_at))
            self.assertTrue(A.gov_waiter_alive(rec, alive_at))
            self.assertEqual(starts, [4242], "asked once, then the memo")
            self.assertEqual(alive_at, {(4242, "s"): 1000.0})
            self.assertTrue(A.gov_waiter_alive(rec, {}), "another caller's memo is empty: asked again")
            self.assertEqual(starts, [4242, 4242])


class MemoisedByTheirInputTest(unittest.TestCase):
    def test_the_platform_id_is_read_once_per_process(self):
        reads = []

        class Runner:
            def run(self, cmd, **kw):
                reads.append(cmd)
                return mock.Mock(stdout='"IOPlatformUUID" = "U-1"')
        A.laptoproleholder._platform_id.cache_clear()
        try:
            with mock.patch.dict(os.environ, {"AGENTCTL_MACHINE_ID": ""}), \
                    mock.patch.object(A.laptoproleholder, "process_runner", lambda: Runner()):
                self.assertEqual((A.machine_id(), A.machine_id()), ("U-1", "U-1"))
            self.assertEqual(len(reads), 1)
            with mock.patch.dict(os.environ, {"AGENTCTL_MACHINE_ID": "pinned"}):
                self.assertEqual(A.machine_id(), "pinned")
        finally:
            A.laptoproleholder._platform_id.cache_clear()

    def test_the_carrying_commit_is_asked_once_per_clone_sha_and_main(self):
        asked = []
        A.onmain._carrier.cache_clear()
        try:
            def landed_state(repo, ref, sha, after=None):
                asked.append((repo, sha))
                return mock.Mock(unknown=False, landed=False)
            with mock.patch.object(A.onmain, "landed_state", landed_state):
                self.assertIsNone(A.onmain._carrier("/r", "a" * 40, "m1"))
                self.assertIsNone(A.onmain._carrier("/r", "a" * 40, "m1"))
                self.assertIsNone(A.onmain._carrier("/r", "a" * 40, "m2"))
            self.assertEqual(len(asked), 2)
        finally:
            A.onmain._carrier.cache_clear()



class SleepLogTest(unittest.TestCase):
    """hostsleep.SleepLog: the host's sleeps are the process's owned memo (Caches.sleep_log), not a module global: `pmset -g
    log` (~3.9 s, 2026-12-22) is read once per SLEEP_LOG_KEPT s by a tick's every reader, and read again once that passed."""
    LOG = "2026-11-01 03:05:44 +0100 Sleep               Entering Sleep state\n2026-11-01 03:21:11 +0100 DarkWake            DarkWake\n"

    def test_one_read_serves_every_reader_until_the_kept_minute_passes(self):
        reads, now = [], [1000.0]
        sleeps = A.SleepLog()
        with mock.patch.dict(os.environ, {"AGENTCTL_SLEEP_LOG": ""}), \
                mock.patch.object(A.hostsleep, "_sleep_log_text", lambda: reads.append(now[0]) or self.LOG), \
                mock.patch.object(A.hostsleep, "epoch_now", lambda: now[0]):
            end = A.sleep_intervals(self.LOG)[0][1]
            self.assertEqual(A.host_slept(end, 3600, sleeps), 927.0)
            now[0] += A.SLEEP_LOG_KEPT - 1
            self.assertTrue(A.lapse_in_sleep({"outcome": "lease expired", "at": "2026-11-01T02:21:11Z"}, sleeps))
            self.assertEqual(reads, [1000.0], "a reader within the kept minute takes what was read")
            now[0] += 1
            sleeps.intervals()
            self.assertEqual(reads, [1000.0, 1000.0 + A.SLEEP_LOG_KEPT], "the kept read goes stale after SLEEP_LOG_KEPT s")

    def test_a_sleep_log_file_is_read_every_time_never_kept(self):
        reads = []
        with mock.patch.dict(os.environ, {"AGENTCTL_SLEEP_LOG": "/a/file"}), \
                mock.patch.object(A.hostsleep, "_sleep_log_text", lambda: reads.append(1) or self.LOG):
            sleeps = A.SleepLog()
            sleeps.intervals()
            sleeps.intervals()
        self.assertEqual(len(reads), 2)



class MainLooksTest(unittest.TestCase):
    """caches.MainLooks: the on-main check's throttles are the caller's (the process's one, on its Caches), not onmain's
    module globals: a fetch of main (~0.5 s) per (clone, sha) and the forge's compare per (o/r, sha), each at most once per
    RED_MAIN_REFETCH across every MainContainment the tick builds; asked again once that passed."""

    def test_main_is_fetched_once_per_clone_and_sha_until_the_refetch_passes(self):
        fetches, now, looks = [], [1000.0], A.MainLooks()
        with mock.patch.object(A.onmain, "git_ok", lambda *a: True), \
                mock.patch.object(A.onmain, "is_ancestor", lambda *a: False), \
                mock.patch.object(A.onmain, "fetch_main", lambda repo: fetches.append(now[0]) or (True, "")), \
                mock.patch.object(A.onmain, "epoch_now", lambda: now[0]):
            self.assertIs(A.MainContainment("/clone", looks=looks).contains("a" * 40), A.Landed.NOT_LANDED)
            now[0] += A.RED_MAIN_REFETCH - 1
            self.assertIs(A.MainContainment("/clone", looks=looks).contains("a" * 40), A.Landed.NOT_LANDED)
            self.assertEqual(fetches, [1000.0], "a second reader within RED_MAIN_REFETCH takes the first fetch")
            A.MainContainment("/clone", looks=A.MainLooks()).contains("a" * 40)
            self.assertEqual(len(fetches), 2, "another caller's MainLooks is its own")
            now[0] += 1
            A.MainContainment("/clone", looks=looks).contains("a" * 40)
            self.assertEqual(fetches[-1], 1000.0 + A.RED_MAIN_REFETCH, "the kept fetch goes stale after RED_MAIN_REFETCH")

    def test_the_forges_no_is_kept_until_the_refetch_passes_its_yes_for_good(self):
        asks, now, status, looks = [], [1000.0], ["behind"], A.MainLooks()
        with mock.patch.object(A.onmain, "gh_json", lambda *a: asks.append(now[0]) or {"status": status[0]}), \
                mock.patch.object(A.onmain, "epoch_now", lambda: now[0]):
            main = A.MainContainment(o_r="o/r", looks=looks)
            self.assertIs(main.contains("b" * 40), A.Landed.NOT_LANDED)
            now[0] += A.RED_MAIN_REFETCH - 1
            self.assertIs(A.MainContainment(o_r="o/r", looks=looks).contains("b" * 40), A.Landed.NOT_LANDED)
            self.assertEqual(len(asks), 1)
            now[0] += 1
            status[0] = "ahead"
            self.assertIs(main.contains("b" * 40), A.Landed.LANDED)
            now[0] += 10 * A.RED_MAIN_REFETCH
            self.assertIs(main.contains("b" * 40), A.Landed.LANDED)
            self.assertEqual(len(asks), 2, "a commit on main stays on main: asked once")


class WorkflowNamesTest(unittest.TestCase):
    """forge.WorkflowNames: the workflows' names a run listing names its runs by are the process's CiRuns' own, not forge's
    module global: the workflows page is read once per repository per WORKFLOW_NAMES_TTL by every listing of that reader,
    another reader's are its own, and a listing asking workflowName with none is refused."""
    PAGE = {"workflows": [{"id": 7, "path": ".github/workflows/main.yml", "name": "Main"}]}

    def test_the_page_is_read_once_per_repository_until_the_ttl_passes(self):
        reads, now = [], [1000.0]
        with mock.patch.object(A.forge, "api", lambda o_r, *a: reads.append((o_r, now[0])) or self.PAGE), \
                mock.patch.object(A.forge, "epoch_now", lambda: now[0]):
            names = A.WorkflowNames()
            self.assertEqual(names.of("o/r"), {7: "Main", ".github/workflows/main.yml": "Main"})
            now[0] += A.WORKFLOW_NAMES_TTL - 1
            names.of("o/r")
            self.assertEqual(reads, [("o/r", 1000.0)], "a second listing within the TTL takes the first read")
            names.of("o/x")
            A.WorkflowNames().of("o/r")
            self.assertEqual(len(reads), 3, "another repository's, and another reader's, are their own")
            now[0] += 1
            names.of("o/r")
            self.assertEqual(reads[-1], ("o/r", 1000.0 + A.WORKFLOW_NAMES_TTL), "the kept names go stale after the TTL")

    def test_a_listing_asking_workflow_names_without_them_is_refused_before_any_read(self):
        with mock.patch.object(A.forge, "api", lambda *a: self.fail("read")):
            with self.assertRaises(TypeError):
                A.forge_run_list("o/r", ["run", "list", "--json", "databaseId,workflowName"], None)



class HeldLeasesTest(unittest.TestCase):
    """leases.HeldLeases: the leases a process holds are its Context's own, not leases.py's module global: a hold joins
    the set it was made with on acquire and leaves it on release, a beat renews only that set's holds, and a lost one
    stops the work naming it."""
    def test_a_beat_renews_the_holds_of_its_own_set_only(self):
        st = A.Store(path=os.path.join(tempfile.mkdtemp(), "store.db"), clock=lambda: 1000.0)
        mine, other = A.HeldLeases(), A.HeldLeases()
        h = A.LeaseHold("check/x#1", 60, 600, store=st, leases=mine)
        self.assertEqual(mine.holds, [])
        self.assertTrue(h.acquire())
        self.assertEqual((mine.holds, other.holds), ([h], []))
        st.release(h.name, h.lease["epoch"], h.lease["secret"])  # taken from under it: the next beat of ITS set says so
        other.beat("p1")
        with self.assertRaisesRegex(A.LeaseLost, "the lease check/x#1"):
            mine.beat("p1")
        h.release()
        self.assertEqual(mine.holds, [])

    def test_the_landing_lease_is_named_and_noted(self):
        st = A.Store(path=os.path.join(tempfile.mkdtemp(), "store.db"), clock=lambda: 1000.0)
        leases = A.HeldLeases()
        h = A.LeaseHold("land/x", 60, 600, store=st, leases=leases)
        self.assertTrue(h.acquire())
        leases.landing = h
        leases.note("push of abc")
        self.assertIn("push of abc", str(st.acquire("land/x", "another", 60, 600)))  # a waiter reads what it does
        st.release(h.name, h.lease["epoch"], h.lease["secret"])
        with self.assertRaisesRegex(A.LeaseLost, "the landing lease land/x"):
            leases.beat("p1")


    def test_a_checker_started_by_the_processor_checks_its_round_under_the_process_leases(self):
        """`waiting check` wires check_entry's round (checkpass.run_check_round) by partial: the leases go in it too, or
        the round's call (check_round(store, repo, d, e, i, clock, own, holding=)) misses them."""
        q, leases, rounds = A.landqueue, A.HeldLeases(), []
        with mock.patch.object(q, "main_clone", lambda repo: repo), mock.patch.object(q, "waiting_repo", lambda a: "/r"), \
                mock.patch.object(q, "run_check_round", lambda *a, **k: rounds.append(k["leases"]) or 0), \
                mock.patch.object(q, "check_entry", lambda repo, eid, clock, st, check_round, **k: check_round(st, repo, "D", {}, 1, clock, None, holding=None)):
            rc = q.waiting_command(A.argparse.Namespace(wcmd="check", entry="e1"), None, None, None, code_restart={},
                                   machine=None, missing_row_said=set(), policy_said={}, production={}, runs=None,
                                   tick_facts={}, watch=None, inbox=None, leases=leases)
        self.assertEqual((rc, rounds), (0, [leases]))


if __name__ == "__main__":
    unittest.main()
