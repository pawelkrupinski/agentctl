"""The store's wire under load (2026-12-22: three times that evening localhost:3014 accepted connections while every
request through the laptop's tunnel timed out for minutes). On ci-runner, sshd's sockets to the store held up to 945 KB
of unread answer each, one connection 63 MB of a single request's answer: whole-table reads (`items("change")`, 19.5 MB
of JSON, 3834 items) queued behind each other on the tunnel's ONE ssh connection, every small call stalled behind them,
timed out and was asked again. The store's answers are gzipped for a client that asks (19.5 MB -> 3.1 MB, 95 ms at level
1), its listen queue holds a burst, and a connection that goes quiet frees its thread."""
import gzip, json, os, socket, sys, tempfile, threading, time, unittest, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from test_phase2 import Phase2Base  # noqa: E402
from harness import case_context  # noqa: E402


def bare_api():
    """A StoreAPI over a store in a temp directory, for a server the test drives at the socket."""
    path = os.path.join(tempfile.mkdtemp(prefix="agentctl-wire-"), "store.db")
    ctx = case_context()
    return A.StoreAPI(A.Store(path=path, clock=A.epoch_now), runs=ctx.runs, link_reads=ctx.caches.link_reads,
                      looks=ctx.caches.main_looks)


class StoreWireTest(Phase2Base):
    def big_store(self):
        for i in range(300):  # an answer well past STORE_GZIP_MIN
            self.st.put_item("change", f"c{i:04d}", "landed", {"branch": f"lane-{i}", "note": "x" * 200})

    def post_items(self, headers):
        req = urllib.request.Request(self.url + "/v1/store/items", data=json.dumps({"args": ["change"], "kwargs": {}}).encode(),
                                     method="POST", headers={"Authorization": "token tok-pawel", **headers})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.headers.get("Content-Encoding"), r.read()

    def test_a_large_answer_is_gzipped_for_a_client_that_asks_and_plain_for_one_that_does_not(self):
        self.big_store()
        enc, body = self.post_items({"Accept-Encoding": "gzip"})
        self.assertEqual(enc, "gzip")
        plain_enc, plain = self.post_items({})
        self.assertIsNone(plain_enc)
        self.assertEqual(json.loads(gzip.decompress(body)), json.loads(plain))
        self.assertLess(len(body) * 5, len(plain))

    def test_the_client_asks_for_gzip_and_reads_it(self):
        self.big_store()
        items = self.remote.items("change")  # RemoteStore's every call goes through open_within
        self.assertEqual(len(items), 300)
        self.assertEqual(items[7]["data"]["branch"], "lane-7")
        req = urllib.request.Request(self.url + "/v1/store/items", method="POST",
                                     data=json.dumps({"args": ["change"], "kwargs": {}}).encode(),
                                     headers=self.remote._headers())
        body = A.open_within(req, 10)
        self.assertEqual(req.get_header("Accept-encoding"), "gzip", "the client asks for gzip")
        self.assertEqual(len(json.loads(body)["result"]), 300, "and hands its caller the plain answer")

    def test_a_w8_pass_reads_its_window_not_every_change_and_the_whole_feed(self):
        """2026-12-22, the outages' cause: W8 read every change item and the event feed from 0 each watchdog minute,
        ~111 MB a pass through a ~1 MB/s tunnel. A pass now reads the window's exits alone, a bounded answer."""
        self.big_store()  # 300 changes that left the queue long ago, each with its exit event
        c = self.st.db()
        c.execute("UPDATE items SET entered_at=entered_at-86400 WHERE type='change'")
        c.close()
        self.st.put_item("change", "fresh", "queued", {"worktree": "/w/a"})
        self.st.transition("change", "fresh", "cancelled", 1, event={"cause": "agent"})
        got = []
        real = A.open_within

        def counting(req, timeout):
            body = real(req, timeout)
            got.append((req.full_url.rsplit("/", 1)[-1], len(body)))
            return body
        A.open_within = counting
        try:
            ok, why = A.inv_w8(A.Clock(), self.remote)
        finally:
            A.open_within = real
        self.assertTrue(ok, why)
        self.assertEqual([name for name, _ in got], ["change_exits"])
        self.assertLess(sum(n for _, n in got), 4096, got)

    def test_a_small_answer_stays_plain(self):
        enc, body = self.post_items({"Accept-Encoding": "gzip"})
        self.assertIsNone(enc)
        self.assertEqual(json.loads(body)["result"], [])


class StoreListenQueueTest(unittest.TestCase):
    def test_the_listen_queue_holds_a_burst_whatever_the_interpreter(self):
        """ci-runner's Python 3.13 listens with http.server's request_queue_size 5 (`ss -ltn`: Send-Q 5 on :3014;
        TcpExtListenOverflows 9416), the laptop's 3.15 with 128: the laptop's tick runs ~15 store calls at once and sshd
        opens one socket per channel, so a burst past 5 had its SYNs dropped while the accept loop was busy. The store
        sets its own queue, never the interpreter's default."""
        srv = A.store_server(bare_api(), "127.0.0.1", 0)
        try:
            self.assertGreaterEqual(type(srv).__dict__.get("request_queue_size", 0), 128)
        finally:
            srv.server_close()


class StoreInheritedSocketTest(unittest.TestCase):
    """SOCKET ACTIVATION (2026-12-23: autopin restarts agentctl-store on ci-runner whenever agentctl's main moves, 10 times
    in 3 hours, each leaving a 2-40 s gap in which the laptop's tunnel got "Connection refused"). systemd's
    agentctl-store.socket owns the listen socket, so the kernel queues connections across a restart; the service serves
    the descriptor it is handed (LISTEN_FDS, fd 3, LISTEN_PID its own) and binds itself only without one."""

    def test_the_descriptor_systemd_hands_over_is_the_one_served(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        port = listener.getsockname()[1]
        srv = A.store_server(bare_api(), "127.0.0.1", 1, listen_socket=socket.socket(fileno=os.dup(listener.fileno())))  # port 1: never bound
        listener.close()
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/v1/state"), timeout=5) as r:
                answered = r.status
        except urllib.error.HTTPError as e:  # 401: no token, and that is an answer from the store
            answered = e.code
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(answered, 401)

    def test_a_connection_made_while_no_server_runs_is_served_by_the_next(self):
        """The restart gap: connect while nobody accepts; the next server on the same descriptor answers it."""
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        port = listener.getsockname()[1]
        early = socket.create_connection(("127.0.0.1", port), timeout=5)
        early.sendall(b"GET /v1/state HTTP/1.0\r\n\r\n")
        srv = A.store_server(bare_api(), "127.0.0.1", 1, listen_socket=socket.socket(fileno=os.dup(listener.fileno())))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.assertTrue(early.recv(64).startswith(b"HTTP/1."))
        finally:
            early.close()
            srv.shutdown()
            srv.server_close()
            listener.close()

    def test_which_descriptor_systemd_passed(self):
        fd = A.systemd_listen_fd
        self.assertEqual(fd({"LISTEN_PID": "42", "LISTEN_FDS": "1"}, 42), 3)
        self.assertIsNone(fd({}, 42))                                         # the laptop and the tests: bind itself
        self.assertIsNone(fd({"LISTEN_PID": "7", "LISTEN_FDS": "1"}, 42))     # inherited from another process: not ours
        self.assertIsNone(fd({"LISTEN_PID": "42", "LISTEN_FDS": "0"}, 42))
        self.assertIsNone(fd({"LISTEN_PID": "42", "LISTEN_FDS": "x"}, 42))


class StoreQuietConnectionTest(unittest.TestCase):
    def test_a_connection_that_sends_nothing_is_closed_and_frees_its_thread(self):
        """A keep-alive connection, or one whose client went away inside the tunnel, held a handler thread forever
        (BaseHTTPRequestHandler's timeout is None)."""
        srv = A.store_server(bare_api(), "127.0.0.1", 0, socket_timeout=0.3)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with socket.create_connection(("127.0.0.1", srv.server_port), timeout=5) as s:
                t = time.monotonic()
                self.assertEqual(s.recv(1), b"")
                self.assertLess(time.monotonic() - t, 3)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
