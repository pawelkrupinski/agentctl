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


if __name__ == "__main__":
    unittest.main()
