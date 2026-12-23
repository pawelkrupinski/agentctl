# agentctl, part `storeapi`: the store over HTTP: its API and the request handler that serves it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import gzip
import json
import os
import re
import socket
import sys
import urllib.parse
import uuid
from functools import partial
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Collection, Iterable
from agentctl.storecalls import served_calls
from agentctl.storeauth import store_token_user
from agentctl.eventrows import legacy_cause
from agentctl.paths import state_root
from agentctl.store import Store, store_errors
from agentctl.ports import RunsReader
from agentctl.cistate import state_read
from agentctl.laptoprole import laptop_role_refusal, laptop_role_speaks
from agentctl.storemetrics import metrics_text
from agentctl.changesubmit import submit_change
from agentctl.waitingcancel import cancel_submitted
from agentctl.caches import MainLooks


# ---------------------------------------------------------------- phase 2: the store over HTTP (design §6.3, §13 phase 2)
# `agentctl store serve` puts the store behind a small HTTP API on ci-runner (:3014, reached through the laptop's
# tunnel; nix/hosts/ci-runner/agentctl.nix runs it). Every request carries `Authorization: token <a store token>`,
# checked by the store itself (THE STORE'S OWN TOKENS below): an --allow-user login gets the whole API, a
# --metrics-user login GET /metrics alone, anyone else 403, no token 401. The reconciler (`agentctl tick` there) opens
# the same database in-process: two units, one WAL file, so a reconciler crash leaves leases, submissions and the event
# feed up. RemoteStore is Store's twin over the API: on the laptop the process store IS one, so the laptop's sync, its
# dispatcher, `red claim` and the fixers' wrappers work against ci-runner's store unchanged.
#
# TWO ROLES, ONE WRITER (owner decision 7, 2026-10-29: no laptop standby reconciler; the laptop's own store and its
# phase-1 tick were deleted in the simplification, docs/simplification-2026-10.md item 2): "server" (`agentctl tick`
# and `store serve` on ci-runner, AGENTCTL_HOST=ci-runner or AGENTCTL_ROLE=server: the database in-process, the tick,
# never the laptop's duties) and "sync" (everywhere else: submit, events -> inbox, the notifier, the state mirror, the
# claims' activity, the fixer dispatcher; it never ticks and has no database of its own). DISASTER RECOVERY needs no
# laptop copy: a lost store.db is rebuilt from the land/* refs and GitHub's runs (design §16), the backup timer keeps
# 24 hourly copies on ci-runner.
STORE_BODY_MAX = 4 << 20     # bytes: a larger request body is refused unread (413)


# THE WIRE UNDER LOAD (2026-12-22: three times that evening localhost:3014 accepted connections while every request
# through the laptop's tunnel timed out for minutes; a kickstart of the tunnel cured it at once). On ci-runner sshd's
# sockets to the store held up to 945 KB of unread answer each, one connection 63 MB of a single request's answer:
# whole-table reads (`items("change")`: 3834 items, 19.5 MB of JSON) queued on the tunnel's ONE ssh connection, every
# small call behind them timed out and was asked again, and the answers already sent for the abandoned ones still had
# to cross the link -- until a kickstart dropped the connection and all it carried.
STORE_GZIP_MIN = 16 << 10    # bytes: a 200 answer this large is gzipped for a client that accepts gzip (19.5 MB -> 3.1 MB, 95 ms at level 1)
STORE_LISTEN_QUEUE = 128     # connections waiting for accept (http.server's default 5 on ci-runner's Python 3.13)
STORE_SOCKET_TIMEOUT = 120   # s a connection may stay silent (an idle keep-alive, a body that never comes) or refuse
#                              to take an answer (a client gone inside the tunnel) before its thread lets it go


def cancel_why(body: Any) -> str | None:
    """The canceller's reason a cancel's body carries (waitingcancel: A CANCEL SAYS WHY), or None."""
    return body.get("why") if isinstance(body, dict) else None


def cancel_by(body: Any) -> str | None:
    """Who cancelled (changecancel.cancel_authority's words) a cancel's body carries, or None."""
    return body.get("by") if isinstance(body, dict) else None


Answer = tuple[int, str, bytes]  # an HTTP answer: (status, content type, body)


REPLY_KEEP = 900  # s a request's answer is kept for a repeat of it (RequestReplies): past the client's outage wait
REPLY_WAIT = 300   # s a repeat waits for the first's answer while that one still runs


class RequestReplies:
    """A REPEATED REQUEST IS ANSWERED, NOT RUN AGAIN (2026-12-22: `land --until-done` crashed on one `Remote end closed
    connection without response`; a write whose answer was lost could not be sent again, it might have landed). Each
    client call unsafe twice (a WRITE, a cancel) carries one request id on every attempt (X-Agentctl-Request,
    remotestore.RemoteStore.call); the first request with an id runs and its answer is kept REPLY_KEEP s, a repeat
    gets that answer (waiting for it while the first still runs). A 5xx answer is not kept: the call failed inside
    the store (its transaction rolled back), so a repeat runs it again. The map is written by the server's request
    threads: `setdefault` on a str key is atomic, so exactly one request claims an id; an answer is a Future, set
    once. Kept in memory, so a store RESTARTED between a write and its repeat has forgotten it (autopin restarts the store
    on every agentctl main move, 10 in 3 h on 2026-12-23, and its socket unit queues the repeat for the new process): the
    answers carry this process's `boot` id, and a repeat naming a boot that is not this one, whose request this process
    never saw, is refused (409, RESTARTED) -- no verdict, as before this replay, never a second run of a write that
    may have landed."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self.clock = clock
        self.boot = uuid.uuid4().hex  # this process's: a client that saw another one's answer may have a write it cannot repeat
        self.kept: dict[str, tuple[float, "Future[Answer]"]] = {}

    def answer(self, request: str, run: Callable[[], Answer], seen_boot: str = "") -> Answer:
        if seen_boot and seen_boot != self.boot and request not in self.kept:
            return RESTARTED
        mine: "Future[Answer]" = Future()
        _at, first = self.kept.setdefault(request, (self.clock(), mine))
        if first is not mine:
            return first.result(timeout=REPLY_WAIT)
        try:
            reply = run()
        except BaseException as e:  # kept for a repeat too, raised here as ever
            mine.set_exception(e)
            raise
        if reply[0] >= 500:
            self.kept.pop(request, None)
        mine.set_result(reply)
        self.forget_before(self.clock() - REPLY_KEEP)
        return reply

    def forget_before(self, t: float) -> None:
        for request, (at, _reply) in list(self.kept.items()):
            if at < t:
                self.kept.pop(request, None)


RESTARTED: Answer = (409, "application/json", json.dumps({
    "error": "StoreRestarted", "message": "RESTARTED: the store restarted since this write was first sent; whether it "
    "landed is unknown (never sent twice)"}).encode())


def request_header(headers: dict[str, str], name: str) -> str:
    return next((v for k, v in headers.items() if k.lower() == name), "").strip()


def request_id(method: str, headers: dict[str, str]) -> str:
    """The client's id of a POST (X-Agentctl-Request), '' for none."""
    return request_header(headers, "x-agentctl-request") if method == "POST" else ""


class StoreAPI:
    """The HTTP API's logic, apart from the socket (tests call handle() directly too)."""

    def __init__(self, store: Store, allow: Iterable[str] = (), metrics: Iterable[str] = (), user_of: Callable[[str], str | None] | None = None, repo: str | None = None, calls: Collection[str] | None = None, *, runs: RunsReader, link_reads: dict[Any, Any], looks: MainLooks):
        self.runs, self.link_reads, self.looks = runs, link_reads, looks
        self.store = store
        self.calls = served_calls() if calls is None else calls  # what it serves (storecalls.py; a test: an older store's)
        self.allow, self.metrics = set(allow), set(metrics)
        self.user_of = user_of or store_token_user
        self.repo = repo
        self.replies = RequestReplies(store.clock)

    def login(self, tok: str) -> str | None:
        """The token's login (None: unknown or revoked). A local check: never cached, so a revoke counts at once."""
        return self.user_of(tok)

    @staticmethod
    def _json(code: int, obj: object):
        return code, "application/json", json.dumps(obj).encode()

    def handle(self, method: str, path: str, headers: dict[str, str], body: bytes = b""):
        u = urllib.parse.urlsplit(path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        refused = self._unauthorized(method, u.path, headers)
        if refused:
            return refused
        request = request_id(method, headers)
        run = partial(self._answer, method, u.path, q, headers, body)
        return self.replies.answer(request, run, request_header(headers, "x-agentctl-boot")) if request else run()

    def _answer(self, method: str, path: str, q: dict[str, str], headers: dict[str, str], body: bytes) -> Answer:
        try:
            return self._dispatch(method, path, q, headers, body)
        except Exception as e:
            return self.error_answer(method, path, e)

    def _dispatch(self, method: Any, path: Any, q: Any, headers: Any, body: Any) -> Any:
        role = next((v for k, v in headers.items() if k.lower() == "x-agentctl-role"), None)
        self._note_contact(path, headers, role)
        args = json.loads(body) if body else {}
        standby = laptop_role_refusal(self.store, path, args, role)
        if standby:
            return self._json(409, {"error": "Standby", "message": standby})
        return self.route(method, path, q, args)

    def error_answer(self, method: Any, path: Any, e: Any) -> Any:
        """The answer to an error out of a request: 409 a store refusal, 404 a name unknown, 400 a bad request, any
        other a 500 with its traceback in the journal, never a dropped connection."""
        if isinstance(e, tuple(store_errors().values())):
            return self._json(409, {"error": type(e).__name__, "message": str(e)})
        if isinstance(e, UnknownCall):  # a newer client's call (version skew): said as such (remotestore.py StoreLacksCall)
            return self._json(404, {"error": "UnknownCall", "message": e.args[0]})
        if isinstance(e, KeyError):
            return self._json(404, {"error": "NotFound", "message": str(e)})
        if isinstance(e, (ValueError, TypeError)):
            return self._json(400, {"error": "BadRequest", "message": str(e)})
        return self.internal_error(method, path, e)

    def _unauthorized(self, method: Any, path: Any, headers: Any) -> Any:
        """The 401 / 503 / 403 answer to a request whose token is missing, unchecked or not allowed (None: allowed)."""
        auth = headers.get("Authorization") or headers.get("authorization") or ""
        m = re.match(r"(?i)(?:token|bearer)\s+(\S+)$", auth.strip())
        if not m:
            return self._json(401, {"error": "Unauthorized",
                                    "message": "Authorization: token <an agentctl store token> required"})
        try:
            who = self.login(m.group(1))
        except Exception as e:
            return self._json(503, {"error": "Unavailable", "message": f"the token could not be checked: {e}"})
        if who not in self.allow and not (who in self.metrics and method == "GET" and path == "/metrics"):
            return self._json(403, {"error": "Forbidden", "message": f"{who or 'this token'} may not call {path}"})
        return None

    def _note_contact(self, path: Any, headers: Any, role: Any) -> Any:
        """A store call from a machine: its leases' clocks run again (Store.contact) -- only for the machine that holds
        the laptop role: a pre-role machine's calls kept "laptop" in contact while the holder slept
        (laptop_role_speaks)."""
        mach = next((v for k, v in headers.items() if k.lower() == "x-agentctl-machine"), None)
        if not mach or not path.startswith("/v1/store/"):
            return
        if mach.strip() == "laptop" and laptop_role_speaks(self.store, role):
            return
        gap = self.store.contact(mach.strip())
        if gap:
            sys.stderr.write(f"agentctl-store: {mach.strip()} back after its silence: its leases paused "
                             f"{int(gap)} s\n")

    def internal_error(self, method: str, path: str, e: Exception):
        """2026-10-29 cutover: `git` missing from the store unit's PATH raised FileNotFoundError out of POST /v1/changes,
        the handler thread died and the client saw only "Remote end closed connection without response". Now the
        traceback goes to the journal and the client gets a 500 naming the error."""
        import traceback
        sys.stderr.write(f"agentctl-store: {method} {path} failed:\n{traceback.format_exc()}")
        sys.stderr.flush()
        return self._json(500, {"error": "Internal", "message": f"{type(e).__name__}: {str(e)[:300]}"})

    def route(self, method: str, p: str, q: dict[str, str], b: dict[str, Any]):
        st = self.store
        if method == "GET" and p == "/metrics":
            return 200, "text/plain; version=0.0.4", metrics_text(st, runs=self.runs, link_reads=self.link_reads, looks=self.looks).encode()
        if method == "GET" and p == "/v1/state":
            return self._json(200, state_read())
        if method == "POST":
            return self._route_post(p, b)
        raise KeyError(f"{method} {p}")

    def _route_post(self, p: Any, b: Any) -> Any:
        st = self.store
        if p == "/v1/changes":
            return self._json(200, submit_change(st, b, self.repo))
        if re.fullmatch(r"/v1/changes/[^/]+:(cancel|abandon)", p):
            eid, how = urllib.parse.unquote(p[len("/v1/changes/"):]).rsplit(":", 1)
            return self._json(200, cancel_submitted(st, eid, how, self.repo, why=cancel_why(b), by=cancel_by(b)))
        if p == "/v1/tick":
            with open(state_root("tick.nudge"), "a"):
                os.utime(state_root("tick.nudge"))
            return self._json(200, {"result": "ok"})
        if p.startswith("/v1/store/"):
            m = p[len("/v1/store/"):]
            if m not in self.calls:
                raise UnknownCall(m)
            args, kwargs = legacy_cause(m, b.get("args", []), b.get("kwargs", {}), getattr(st, m))
            # `replays`: this store answers a repeated request id from memory (RequestReplies; RemoteStore.replays)
            return self._json(200, {"result": getattr(st, m)(*args, **kwargs), "replays": True,
                                    "boot": self.replies.boot})
        raise KeyError(f"POST {p}")


class UnknownCall(KeyError):
    """A store call this server does not serve (storecalls.served_calls): a newer client's (404 `UnknownCall`)."""


class StoreApiEndpoint(BaseHTTPRequestHandler):
    """One HTTP request of the store's API; `api` (a StoreAPI) is set on the subclass store_server makes."""
    protocol_version = "HTTP/1.1"
    api: Any = None

    def _answer(self, method: Any) -> Any:
        """(code, content type, body) of the request: no token is answered before any body is read, a body over
        STORE_BODY_MAX unread (413)."""
        n = int(self.headers.get("Content-Length") or 0)
        if not (self.headers.get("Authorization") or "").strip():
            self.close_connection = True
            return self.api.handle(method, self.path, dict(self.headers), b"")
        if n > STORE_BODY_MAX:
            self.close_connection = True
            return self.api._json(413, {"error": "TooLarge", "message": f"a body over {STORE_BODY_MAX} bytes"})
        body = self.rfile.read(n) if n else b""
        return self.api.handle(method, self.path, dict(self.headers), body)

    def _go(self, method: Any) -> Any:
        try:
            code, ctype, out = self._answer(method)
        except Exception as e:  # the last resort (handle() answers its own errors): a 500, never a dropped connection
            code, ctype, out = self.api.internal_error(method, self.path, e)
        gzipped = wants_gzip(code, out, self.headers.get("Accept-Encoding") or "")
        if gzipped:
            out = gzip.compress(out, 1)
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if gzipped:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
        except OSError as e:  # the client gave up (a reset, a broken pipe) or stopped reading: one line, not a traceback
            self.close_connection = True
            sys.stderr.write(f"agentctl-store: {method} {self.path}: the answer ({len(out)} bytes) was not taken: {e}\n")

    def do_GET(self) -> Any:
        self._go("GET")

    def do_POST(self) -> Any:
        self._go("POST")

    def log_message(self, format: str, *args: Any) -> None:  # the journal gets one line per non-2xx answer only
        if args and str(args[1] if len(args) > 1 else "").startswith(("4", "5")):
            sys.stderr.write("agentctl-store: %s\n" % (format % args))


def wants_gzip(code: int, out: bytes, accept_encoding: str) -> bool:
    """Whether an answer goes gzipped: a 200 of STORE_GZIP_MIN bytes or more to a client accepting gzip (an error's body
    stays plain, read as it is by the client's error path)."""
    return code == 200 and len(out) >= STORE_GZIP_MIN and "gzip" in accept_encoding.lower()


class StoreHttpServer(ThreadingHTTPServer):
    """The store's listener: its own listen queue, whatever the interpreter's default (STORE_LISTEN_QUEUE)."""
    request_queue_size = STORE_LISTEN_QUEUE
    daemon_threads = True


def store_server(api: StoreAPI, host: str, port: int, socket_timeout: float = STORE_SOCKET_TIMEOUT, listen_socket: socket.socket | None = None):
    """A StoreHttpServer serving api (returns it; serve_forever() is the caller's). socket_timeout: each connection's
    (STORE_SOCKET_TIMEOUT). listen_socket: a socket already bound and listening (systemd's, kept by its .socket unit across
    this process's restarts, so the kernel queues a new connection instead of refusing it); host and port are then unread."""
    handler = type("Handler", (StoreApiEndpoint,), {"api": api, "timeout": socket_timeout})
    if listen_socket is None:
        return StoreHttpServer((host, port), handler)
    srv = StoreHttpServer((host, port), handler, bind_and_activate=False)
    srv.socket.close()  # the one the constructor made, never bound
    srv.socket = listen_socket
    srv.server_address = listen_socket.getsockname()
    return srv


# A REVOKE NEEDS NO SECRET, SO THE ROLE GUARDS IT TOO (2026-11-19: all night every family owner ended "STOPPED: the
# owner's heartbeat lease was lost" and was restarted into the same end -- outside-gate 23 times, convergence 5,
# main-tests 7 -- and an owner's red fixer with it. Each owner lease was revoked seconds after a good renewal,
# "ORPHANED: ... its wrapper ended (IDLE: no red of convergence for 6 h)": a verdict this laptop's convergence owner
# never wrote. pawel-mbp, its tunnel up all night, ran an agentctl from before the role, and its orphan reaper judged
# Pro-2's leases by its own owner records and its own processes. The store refused it acquire and take, never revoke.)
# A client naming no role -- an agentctl from before it -- is refused for good once a role was ever held, the holder
# asleep or not; one naming another machine is refused while the holder's role lives (past it, it takes the role).
