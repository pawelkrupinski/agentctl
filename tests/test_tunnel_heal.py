"""THE TUNNEL HEALS ITSELF (2026-12-22): tunnelheal's pure decision -- kick the laptop's tunnel, wait, or tell the owner
-- and the tunnel watch acting on it when the probe's tiny answer gets through but the store's own reads time out."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from fake_clock import FakeClock  # noqa: E402

H = A.TunnelHeal
GAP, WAIT = A.TUNNEL_KICK_MIN_GAP, A.TUNNEL_RESTORE_WAIT


class TunnelHealDecisionTest(unittest.TestCase):
    def test_an_answering_tunnel_is_never_kicked(self):
        self.assertEqual(A.tunnel_heal(False, [], False, 1000), H.QUIET)
        self.assertEqual(A.tunnel_heal(False, [900.0, 990.0], False, 1000), H.QUIET)

    def test_failing_under_the_threshold_is_no_failure(self):
        self.assertFalse(A.tunnel_failing(1, 0.0), "one failed probe")
        self.assertFalse(A.tunnel_failing(0, A.STORE_SILENT_KICK - 1), "one failed store read, or two too close")
        self.assertTrue(A.tunnel_failing(2, 0.0), "two failed probes in a row")
        self.assertTrue(A.tunnel_failing(0, A.STORE_SILENT_KICK), "two failed store reads 30 s apart, the probe passing")

    def test_over_the_threshold_it_kicks(self):
        self.assertEqual(A.tunnel_heal(True, [], False, 1000), H.KICK)

    def test_a_recent_kick_is_given_time(self):
        self.assertEqual(A.tunnel_heal(True, [1000.0], False, 1000 + GAP - 1), H.WAIT)
        self.assertEqual(A.tunnel_heal(True, [1000.0], False, 1000 + GAP), H.KICK, "at most one kick per gap")

    def test_two_failed_kicks_tell_the_owner_once_and_the_kicks_go_on(self):
        kicks = [1000.0, 1000.0 + GAP]
        self.assertEqual(A.tunnel_heal(True, kicks, False, kicks[-1] + WAIT - 1), H.WAIT)
        self.assertEqual(A.tunnel_heal(True, kicks, False, kicks[-1] + WAIT), H.NOTIFY)
        self.assertEqual(A.tunnel_heal(True, kicks, True, kicks[-1] + WAIT + 5), H.WAIT, "told once")
        self.assertEqual(A.tunnel_heal(True, kicks, True, kicks[-1] + GAP), H.KICK)
        self.assertEqual(A.tunnel_heal(True, [1000.0], False, 1000 + GAP + WAIT), H.KICK, "one kick is no reason to tell")

    def test_the_store_silence_reads_state_json_store_error(self):
        self.assertEqual(A.store_silent_for(None, 1000), 0.0)
        self.assertEqual(A.store_silent_for({"since": 900.0, "at": 960.0}, 1000), 60.0)
        self.assertEqual(A.store_silent_for({"since": 900.0, "at": 960.0}, 960 + A.STORE_ERROR_FRESH + 1), 0.0, "stale")


class TunnelWatchSelfHealTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = os.environ.get("AGENTCTL_TUNNEL_STATE")
        os.environ["AGENTCTL_TUNNEL_STATE"] = os.path.join(self.tmp.name, "t.json")
        self.kicks, self.opened = [], []
        self.saved_open = A.open_outage
        A.open_outage = lambda store, kind, text, *a, **k: self.opened.append((kind, text))
        self.ctx = case_context()

    def tearDown(self):
        A.open_outage = self.saved_open
        A.state_update(store_error=None)
        if self.saved is None:
            os.environ.pop("AGENTCTL_TUNNEL_STATE", None)
        else:
            os.environ["AGENTCTL_TUNNEL_STATE"] = self.saved
        self.tmp.cleanup()

    def watch(self, t, probe="ok"):
        return A.tunnel_watch(None, t, lambda: probe, lambda: self.kicks.append(t), lambda: 0.0, inbox=self.ctx.inbox)

    def test_the_probe_passing_while_the_store_reads_time_out_is_kicked_then_told(self):
        """2026-12-22: GET / got through now and then, GET /v1/state with a token never did; nothing kicked for many
        minutes. Now: two failed reads 30 s apart kick at once, a second kick a gap later, the owner hears after that."""
        A.state_update(store_error={"since": 1000.0, "at": 1000.0, "why": "GET /v1/state: timed out"})
        self.assertEqual(self.watch(1005), "ok", "one failed read is no outage")
        A.state_update(store_error={"since": 1000.0, "at": 1030.0, "why": "GET /v1/state: timed out"})
        self.assertEqual(self.watch(1031), "kicked")
        A.state_update(store_error={"since": 1000.0, "at": 1150.0, "why": "GET /v1/state: timed out"})
        self.assertEqual(self.watch(1151), "down", "the kick is given its gap")
        A.state_update(store_error={"since": 1000.0, "at": 1211.0, "why": "GET /v1/state: timed out"})
        self.assertEqual(self.watch(1031 + GAP), "kicked")
        A.state_update(store_error={"since": 1000.0, "at": 1031 + GAP + WAIT, "why": "GET /v1/state: timed out"})
        self.assertEqual(self.watch(1031 + GAP + WAIT), "escalated")
        self.assertEqual(self.kicks, [1031, 1031 + GAP])
        [(kind, text)] = self.opened
        self.assertEqual(kind, "STALLED")
        self.assertIn("restarted the tunnel 2 times", text)
        self.assertIn("timed out", text)
        self.assertNotIn("kickstart", text, "the owner is not told to restart the tunnel: agentctl did")
        self.assertEqual(self.watch(1031 + GAP + WAIT + 5), "down", "told once")
        A.state_update(store_error=None)
        self.assertEqual(self.watch(1031 + GAP + WAIT + 10), "restored")
        self.assertEqual(self.watch(1031 + GAP + WAIT + 15), "ok")


class WuDefersToTheSelfHealTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = os.environ.get("AGENTCTL_TUNNEL_STATE")
        os.environ["AGENTCTL_TUNNEL_STATE"] = os.path.join(self.tmp.name, "t.json")
        self.saved_role = os.environ.get("AGENTCTL_ROLE")
        os.environ.pop("AGENTCTL_ROLE", None)

    def tearDown(self):
        A.state_update(store_error=None)
        for k, v in (("AGENTCTL_TUNNEL_STATE", self.saved), ("AGENTCTL_ROLE", self.saved_role)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_wu_holds_while_the_tunnel_watch_is_restarting_the_tunnel_and_tells_no_kickstart(self):
        clock = FakeClock(10_000.0)
        A.state_update(store_error={"since": 10_000.0 - 600, "at": 10_000.0, "why": "GET /v1/state: timed out"})
        A.write_json_file(A.tunnel_state_path(), {"fails": 0, "kicks": [10_000.0 - 100], "escalated": False})
        ok, why = A.inv_wu(clock, None, listening=lambda port: True)
        self.assertIs(ok, True, why)
        self.assertIn("restarting", why)
        A.write_json_file(A.tunnel_state_path(), {"fails": 0, "kicks": [], "escalated": False})
        ok, why = A.inv_wu(clock, None, listening=lambda port: True)
        self.assertIs(ok, False)
        self.assertNotIn("kickstart", why)
        self.assertIn("tunnel watch", why)


if __name__ == "__main__":
    unittest.main()
