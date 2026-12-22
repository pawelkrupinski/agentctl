"""One status model (docs/simplification-2026-10.md item 4): `status --line`, `status`, `red status`, `ci-why --summary
--cached` and the status page all render from status_data(), so they can never disagree."""
import contextlib, io, os, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from status_helpers import status_line  # noqa: E402
from harness import case_context  # noqa: E402


class StatusModelTest(unittest.TestCase):
    def setUp(self):
        self.saved = os.environ.get("AGENTCTL_STATE_ROOT")
        os.environ["AGENTCTL_STATE_ROOT"] = tempfile.mkdtemp()
        self.addCleanup(lambda: os.environ.__setitem__("AGENTCTL_STATE_ROOT", self.saved) if self.saved
                        else os.environ.pop("AGENTCTL_STATE_ROOT", None))
        self.t = A.epoch_now()

    def out(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = A.main(argv)
        return rc, buf.getvalue().strip()

    def test_the_line_the_page_and_ci_why_say_the_same_gate(self):
        A.state_update(tick_at=self.t - 3, waiting=["/x/movies-wt-a"], queued=[],
                       summary={"at": int(self.t - 10), "repo": A.SHORT["movies"], "line": "gate RED (main #9 -> NOBODY)"})
        h = A.status_data(memos=case_context().caches.status, machine=A.machine_probe(A.knob_machine()), only=("header",), store=None, now_=self.t, clock=case_context().clock)["header"]
        self.assertEqual(h["gate_text"], "gate RED (main #9 -> NOBODY)")
        self.assertEqual(status_line(self.t), h["line"])
        self.assertEqual(self.out(["status", "--line"])[1], status_line())
        rc, text = self.out(["ci-why", "--summary", "--cached", "--repo", "movies"])
        self.assertEqual((rc, text), (1, h["gate_text"]))
        self.assertTrue(self.out(["status"])[1].startswith(h["line"]))

    def test_the_dispatcher_section_says_whether_the_off_file_is_there(self):
        """The status model reads the DISPATCH_OFF file and passes it on: the section is the file's presence."""
        def off_flag():
            sections = A.status_data(memos=case_context().caches.status, machine=A.machine_probe(A.knob_machine()),
                                     store=A.Store(clock=A.epoch_now), now_=self.t, only=("dispatcher",), clock=case_context().clock)
            return sections["dispatcher"]["off_flag"]
        flag = A.reds_dir("DISPATCH_OFF")
        if os.path.exists(flag):
            os.unlink(flag)
        self.addCleanup(lambda: os.path.exists(flag) and os.unlink(flag))  # reds_dir is shared by the process's tests
        self.assertFalse(off_flag())
        os.makedirs(os.path.dirname(flag), exist_ok=True)
        open(flag, "w").close()
        self.assertTrue(off_flag())

    def test_the_line_reads_the_snapshot_only_within_its_budget(self):
        """2026-11-22: the owner's status line read "gate ?" -- ~/bin/claude-statusline gives `status --line` a short
        timeout, and it took 2-4.6 s: cmd_status asked the store (laptop_role_standby, an RPC over the lossy tunnel) for
        a STANDBY line that --line never prints. The line is the processor's snapshot alone: no RPC, no network."""
        A.state_update(tick_at=self.t - 3, waiting=[], queued=[],
                       summary={"at": int(self.t - 10), "repo": A.SHORT["movies"], "line": "gate green"})
        asked = []
        names = ("laptop_role_standby", "on_ci_runner")
        saved = {n: getattr(A, n) for n in names}
        self.addCleanup(lambda: [setattr(A, n, v) for n, v in saved.items()])
        A.laptop_role_standby = lambda *x, **k: (asked.append("standby"), time.sleep(3), "standby")[2]
        A.on_ci_runner = lambda: False
        import socket
        real = socket.create_connection
        socket.create_connection = lambda *x, **k: (asked.append("network"), real(*x, **k))[1]
        self.addCleanup(lambda: setattr(socket, "create_connection", real))
        t0 = time.monotonic()
        rc, line = self.out(["status", "--line"])
        took = time.monotonic() - t0
        self.assertEqual((rc, asked), (0, []), "the line asked the store or the network")
        self.assertIn("gate green", line)
        self.assertLess(took, 0.5, f"status --line took {took:.2f} s")

    def test_red_status_reads_the_sync_loops_snapshot_within_its_budget(self):
        """2026-11-22: `agentctl red status` timed out at 8 s under load ("reds: unread (no answer within 8 s)"): every
        call read ci-runner's store over the tunnel and ran git per red. The laptop's sync writes the rendered red
        status each cycle (red-status.json); a call prints it while fresh -- no store, no network -- and says its age."""
        class NoStore:
            def __getattr__(self, name):
                raise AssertionError(f"red status touched the store ({name})")
        A.write_json(A.red_status_snapshot_path(), {"at": self.t - 20, "text": "reds (1 open):\n  leased  Main #1 k: x"})
        t0 = time.monotonic()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = A.red_status(NoStore(), now=case_context().clock.time, text_of=lambda store, verbose=False: A.red_status_text(store, verbose, clock=case_context().clock, runs=case_context().runs, tick_facts=case_context().caches.tick_facts, production=case_context().caches.production, identity_known=case_context().caches.identity_known, machine=case_context().machine, status_memos=case_context().caches.status, inbox=case_context().inbox))
        took = time.monotonic() - t0
        self.assertEqual(rc, 0)
        self.assertIn("leased  Main #1 k: x", buf.getvalue())
        self.assertIn("as of 20 s ago", buf.getvalue())
        self.assertLess(took, 0.5, f"red status took {took:.2f} s")

    def test_a_stale_red_status_snapshot_is_read_live(self):
        A.write_json(A.red_status_snapshot_path(), {"at": self.t - 3600, "text": "reds: STALE"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            A.red_status(object(), now=case_context().clock.time, text_of=lambda store, verbose: "reds: read live")
        self.assertNotIn("STALE", buf.getvalue())
        self.assertIn("reds: read live", buf.getvalue())

    def test_a_stale_or_missing_gate_reads_unread_everywhere(self):
        self.assertEqual(A.status_gate_text({}, self.t), "gate UNREAD (as of never: no fresh published gate)")
        A.state_update(tick_at=self.t, summary={"at": int(self.t - 3600), "repo": A.SHORT["movies"], "line": "gate green"})
        h = A.status_header(self.t, case_context().clock, probes=False)
        self.assertTrue(h["gate_text"].startswith("gate UNREAD (as of "), h["gate_text"])
        self.assertIn(h["gate_text"], h["line"])
        rc, text = self.out(["ci-why", "--summary", "--cached", "--repo", "movies"])
        self.assertEqual(rc, 2)
        self.assertTrue(text.startswith("gate UNREAD (as of "), text)

    def test_red_status_is_the_models_reds_families_and_dispatcher(self):
        st = A.process_store(A.epoch_now)
        st.put_item("red", "k1", "offered", {"key": "k1", "workflow": "Main", "last_run": {"number": 20}, "jobs": ["test"],
                                             "gate": True})
        saved = A.cached_dispatch_blocker
        A.cached_dispatch_blocker = lambda memo, now, ttl=60: None
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                A.red_status(st, now=case_context().clock.time, text_of=lambda store, verbose=False: A.red_status_text(store, verbose, clock=case_context().clock, runs=case_context().runs, tick_facts=case_context().caches.tick_facts, production=case_context().caches.production, identity_known=case_context().caches.identity_known, machine=case_context().machine, status_memos=case_context().caches.status, inbox=case_context().inbox))
            m = A.status_data(memos=case_context().caches.status, machine=A.machine_probe(A.knob_machine()), store=st, now_=st.clock(), only=("reds", "families", "owners", "dispatcher"), clock=case_context().clock)
        finally:
            A.cached_dispatch_blocker = saved
        self.assertEqual(buf.getvalue().strip(), A.render_red_status(m))
        self.assertIn("Main #20 [test] k1: offered", buf.getvalue())
        self.assertIn("dispatcher: ON; fixers alive: 0/", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
