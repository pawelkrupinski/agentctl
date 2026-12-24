# agentctl, part `remotestore`: the store over HTTP: RemoteStore, the phase-2 API's client, its retries of an unsent call, and the machine its calls speak for
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import gzip
import json
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable
from agentctl.statefile import read_json_file, read_text_or, write_json_file
from agentctl.storecalls import STORE_CALLS, StoreCall
from agentctl.storeknobs import STORE_RETRY_CAP, knob_store_retries, knob_store_retry_base, knob_store_url
from agentctl.core import SHORT, attempt, host_role
from agentctl.paths import state_root
from agentctl.store import StoreAuthFailed, StoreLacksCall, StoreRefused, StoreUnavailable, store_errors
from agentctl.storetoken import token
from agentctl.laptoproleholder import laptop_role_holder
from agentctl.clock import wall_sleep
from agentctl.knobread import env_text


def contact_machine() -> str | None:
    """The machine this process's store calls speak for (A SILENT MACHINE'S LEASE CLOCKS PAUSE): `laptop` for the
    laptop's agentctl (the sync role on macOS: its holders are `laptop:...`), else None. ($AGENTCTL_MACHINE is the
    tests' fixed machine, JSON: machine.machine_probe; it once named this too, so every test's store call spoke for a
    machine named by that JSON.)"""
    return machine_of(host_role(), sys.platform)


def machine_of(role: str, platform: str) -> str | None:
    """`laptop` for the sync role on macOS (the laptop's agentctl), else None."""
    return "laptop" if role == "sync" and platform == "darwin" else None


class _StoreTransient(Exception):
    """One failed attempt of a store call; unsent: it never reached the server (safe to send again); answered: the
    store answered it with an error (a 5xx: it ran and failed, and it keeps no answer to replay)."""

    def __init__(self, msg: str, unsent: bool = False, answered: bool = False) -> None:
        super().__init__(msg)
        self.unsent, self.answered = unsent, answered


def repeat_boot(named: str, e: _StoreTransient, known: str) -> str:
    """The store process a call's next attempt names (X-Agentctl-Boot): once an attempt may have run (neither unsent
    nor answered), the boot known when it was sent, for every later repeat whatever failed since -- a refused
    connection while the store restarts says nothing about the write it may have landed."""
    if named:
        return named
    return "" if e.unsent or e.answered else known


def retry_pause(failed: int, waited: float, resend: bool, *, tries: int, patience: float | None,
                base: float) -> float | None:
    """The pause before sending a store call again after its attempt number `failed` (from 0) failed, `waited` s into
    the call, or None: give up (StoreUnavailable). `resend`: the call may be sent again at all (a read, a call harmless
    twice, one that never left, or one the store replays: RemoteStore.call). With `patience` (s) the call keeps trying
    while the next pause still ends within it; without, it tries `tries` times more. Pure."""
    pause = min(STORE_RETRY_CAP, base * (2 ** failed))
    if not resend:
        return None
    if patience is None:
        return pause if failed < tries else None
    return pause if waited + pause <= patience else None


def http_client_errors():
    import http.client
    return http.client.HTTPException


def open_within(req: urllib.request.Request, timeout: float) -> bytes:
    """The answer's body, read within `timeout` s IN ALL. urlopen's timeout bounds each socket read, so a link
    trickling a byte now and then never timed out (2026-11-27, the e2e slow link: `status` over a throttled proxy was
    still reading after 45 s against its 15 s bound). The read runs in a daemon thread the caller waits on for
    `timeout`: past it the call fails as a timeout like any other (the thread ends with its connection, or the
    process). Its errors are the caller's, as raised. It asks for a gzipped answer (the store's STORE_GZIP_MIN: a
    whole-table read crosses the laptop's tunnel at a sixth of its size) and hands back the plain one."""
    got: dict[str, Any] = {}
    req.add_header("Accept-Encoding", "gzip")

    def fetch() -> None:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                got["body"] = gzip.decompress(raw) if r.headers.get("Content-Encoding") == "gzip" else raw
        except BaseException as e:  # handed to the caller, raised there
            got["error"] = e
    reader = threading.Thread(target=fetch, name="store-call", daemon=True)
    reader.start()
    reader.join(timeout)
    if reader.is_alive():
        raise TimeoutError(f"no whole answer within {timeout:.0f} s")
    if "error" in got:
        raise got["error"]
    return bytes(got["body"])


LACKING_RECHECK = 600  # s a call the store said it lacks is answered from memory (StoreLacksCall) before it is asked again


def lacking_path() -> str:
    """{"<store url> <path>": when the store said it has no such call}: shared by this host's processes (the sync, a
    `land`), so none of them re-sends a call the store just refused as unknown."""
    return state_root("store-lacking.json")


def lacks_call(e_code: int, path: str, b: dict[str, Any]) -> bool:
    """Whether a 404 says the store has no such CALL (a newer client's, version skew) rather than no such item: the
    server's `UnknownCall`, or the KeyError of a server before it, whose message is the method's name quoted."""
    if e_code != 404 or not path.startswith("/v1/store/"):
        return False
    name = path[len("/v1/store/"):]
    return b.get("error") == "UnknownCall" or b.get("message") == repr(name)


def lacking_text(url: str, path: str) -> str:
    return (f"the store at {url} has no `{path.rsplit('/', 1)[-1]}`: it runs an older agentctl than this client "
            f"(version skew: ci-runner's pin behind ~/bin); kept, asked again in {LACKING_RECHECK // 60} min")


def _raise_http_error(e: urllib.error.HTTPError, method: str, path: str, url: str = "", t: float = 0.0) -> None:
    """The store's answer to a failed call, as its exception: an auth failure, the store's own error class, a call the
    store lacks (remembered), a transient one (retried by `call`), else unavailable."""
    b: Any = attempt(lambda: json.loads(e.read() or b"{}"), {}, catch=(ValueError,))
    said = f"{method} {path}: HTTP {e.code} {b.get('message') or e.reason}"
    if e.code in (401, 403):
        raise StoreAuthFailed(said) from None
    if lacks_call(e.code, path, b if isinstance(b, dict) else {}):
        write_json_file(lacking_path(), {**read_json_file(lacking_path()), f"{url} {path}": t})
        raise StoreLacksCall(lacking_text(url, path)) from None
    cls = store_errors().get(b.get("error", ""))
    if cls:
        raise cls(b.get("message") or "")
    if e.code in (500, 502, 503, 504):  # the tunnel, the service between restarts, a busy database (a 500: retried
        # only when the call is safe -- `database is locked` after the 30 s busy timeout)
        raise _StoreTransient(said, e.code == 503, answered=True) from None
    if e.code == 400:  # the store's own refusal (StoreAPI: a ValueError or TypeError of the call)
        raise StoreRefused(said) from None
    raise StoreUnavailable(said) from None


def _remote_call(call: StoreCall) -> Callable[..., object]:
    """RemoteStore's method for one call of the table: Store's method of that name, over the API."""
    def method(self: "RemoteStore", *args: object, **kwargs: object) -> object:
        return self.rpc(call, args, kwargs)
    method.__name__ = method.__qualname__ = call.name
    method.__doc__ = f"Store.{call.name}({call.args.replace(' ', ', ')}) over the API ({call.kind}, since v{call.since})."
    return method


# THE STORE'S CALLS AS METHODS, made from the table where the client is defined (storecalls.py): a process importing
# this module alone has every one (2026-11-26: the server module set them on the class, so it had no `events`)
RemoteCalls = type("RemoteCalls", (), {c.name: _remote_call(c) for c in STORE_CALLS})


class RemoteStore(RemoteCalls):  # type: ignore[misc,valid-type]
    """Store's methods over the phase-2 API (`POST /v1/store/<method>`: every call of storecalls.STORE_CALLS), plus the
    §6.3 calls the sync needs. The token is the caller's own store token ($AGENTCTL_STORE_TOKEN, else the one agentctl
    reads for movies)."""

    needs_token = True  # a call goes out with the caller's token (the file store reads a local database: Store.needs_token)

    def __init__(self, url: str, tok: str | None = None, *, clock: Callable[[], float], timeout: int = 60,
                 retries: int | None = None, machine: str | None = None,
                 sleep: Callable[[float], None] | None = None, patience: float | None = None) -> None:
        """machine: the machine the calls speak for (X-Agentctl-Machine), None for this host's (contact_machine).
        patience: s a call keeps asking through an outage, saying so each pass (STORE_OUTAGE_WAIT: `land --until-done`), instead of
        its `retries`. sleep: the pause between attempts (the wall's by default)."""
        self.url, self._tok, self.clock, self.timeout = url.rstrip("/"), tok, clock, timeout
        self.retries, self.machine, self.patience = retries, machine, patience
        self.sleep = sleep or wall_sleep  # wall: waits on a real connection to come back
        self.path = self.url
        # set once the store's answer said it replays a repeated request id (rpc): from then on a write whose request
        # may have reached it is sent again under the same id, answered from the store's memory if it ran. An older
        # store never says so, and a write that may have reached it stays unsent twice (version skew).
        self.replays = threading.Event()
        self.boot = ""  # the store process that said so (its answers' `boot`): a repeat names it, so a restarted store refuses it

    def _token(self) -> str:
        return self._tok or env_text("AGENTCTL_STORE_TOKEN") or token(SHORT["movies"])

    def call(self, method: str, path: str, body: object = None, timeout: float | None = None,
             safe: bool = False) -> dict[str, Any] | None:
        """One API call, retried through a transient failure (a reset, a refusal, a timeout, a 502/503/504) with
        backoff: STORE_RETRIES times, or for `patience` s (retry_pause). A call that may have taken effect (a mutation
        whose request was sent) is retried only when it never reached the server (refused), or when the store replays
        a repeated request: every attempt of such a call carries its one request id (X-Agentctl-Request), and the
        store answers a repeat from its memory of the first (storeapi.RequestReplies), so a write lands once. What is
        still failing after that raises StoreUnavailable: no verdict either way -- never "lost"."""
        self._refuse_lacking(path)
        safe = safe or method == "GET"
        request = "" if safe else uuid.uuid4().hex  # only a call unsafe twice is remembered by the store
        tries = int(knob_store_retries()) if self.retries is None else self.retries
        t0, failed, boot = self.clock(), 0, ""
        while True:
            known = self.boot  # the store process this attempt goes to, as far as this client knows when sending it
            try:
                return self._call_once(method, path, body, timeout, request, boot)
            except _StoreTransient as e:
                self.sleep(self._pause_or_give_up(e, safe, failed, self.clock() - t0, tries))
                failed += 1
                boot = repeat_boot(boot, e, known)

    def _pause_or_give_up(self, e: _StoreTransient, safe: bool, failed: int, waited: float, tries: int) -> float:
        """The pause before attempt `failed` + 1 of a call (retry_pause), said each pass; StoreUnavailable: give up."""
        replayed = self.replays.is_set() and not e.answered  # a lost answer the store kept
        pause = retry_pause(failed, waited, safe or e.unsent or replayed, tries=tries, patience=self.patience,
                            base=knob_store_retry_base())
        self._say_waiting(e, waited, pause)
        if pause is None:
            raise StoreUnavailable(str(e)) from None
        return pause

    def _say_waiting(self, e: Exception, waited: float, pause: float | None) -> None:
        """A patient store's state on each failed pass (stderr): what failed and how long it waits yet."""
        if self.patience is not None:
            then = f"asking again in {pause:.0f} s" if pause is not None else "giving up"
            sys.stderr.write(f"agentctl: STORE UNREACHABLE ({e}): {waited:.0f} s of {self.patience:.0f} s waited, "
                             f"{then}\n")
            sys.stderr.flush()

    def _refuse_lacking(self, path: str) -> None:
        """StoreLacksCall, without the network, for a call the store said it lacks within LACKING_RECHECK."""
        said = read_json_file(lacking_path()).get(f"{self.url} {path}")
        if said is not None and 0 <= self.clock() - float(said) < LACKING_RECHECK:
            raise StoreLacksCall(lacking_text(self.url, path), remembered=True)

    def _headers(self) -> dict[str, str]:
        hdrs = {"Authorization": f"token {self._token()}", "Content-Type": "application/json"}
        machine = self.machine or contact_machine()
        if machine:
            hdrs["X-Agentctl-Machine"] = machine
        if host_role() == "sync":  # which machine this laptop is (laptop_role_refusal): every sync client names it
            hdrs["X-Agentctl-Role"] = laptop_role_holder()
        return hdrs

    def _call_once(self, method: str, path: str, body: object = None, timeout: float | None = None,
                   request: str = "", boot: str = "") -> dict[str, Any] | None:
        data = json.dumps(body).encode() if body is not None else None
        hdrs = {**self._headers(), **({"X-Agentctl-Request": request} if request else {}),
                **({"X-Agentctl-Boot": boot} if request and boot else {})}
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=hdrs)
        try:
            return json.loads(open_within(req, timeout or self.timeout) or b"null")
        except urllib.error.HTTPError as e:
            _raise_http_error(e, method, path, self.url, self.clock())
        except (urllib.error.URLError, OSError, ValueError, http_client_errors()) as e:
            reason = getattr(e, "reason", e)
            raise _StoreTransient(f"{method} {path}: {e}", isinstance(reason, ConnectionRefusedError)) from None

    def rpc(self, call: StoreCall, args: tuple[object, ...], kwargs: dict[str, object]) -> object:
        answer = self.call("POST", f"/v1/store/{call.name}", {"args": list(args), "kwargs": kwargs}, safe=call.retry_safe)
        if answer is None:
            raise StoreUnavailable(f"POST /v1/store/{call.name}: an empty answer")
        self._learn_replay(answer)
        return answer["result"]

    def _learn_replay(self, answer: dict[str, Any]) -> None:
        """Note an answer that says its store replays a repeated request id, and which process of it said so."""
        if answer.get("replays"):
            self.replays.set()
            self.boot = str(answer.get("boot") or "")

    def state(self) -> dict[str, Any] | None:
        return self.call("GET", "/v1/state")

    def submit(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        return self.call("POST", "/v1/changes", entry, safe=bool(entry.get("id")))  # an id: the same change twice

    def cancel_change(self, eid: str, how: str = "cancel", why: str | None = None, by: str | None = None) -> dict[str, Any] | None:
        """Cancel change eid; `why`: the canceller's reason, kept on the item and said in its event; `by`: who (its own
        worktree, its own session, the owner), making the event a `change-cancelled` record."""
        body = {**({"why": why} if why else {}), **({"by": by} if by else {})}
        return self.call("POST", f"/v1/changes/{urllib.parse.quote(eid, safe='')}:{how}", body)

    def nudge(self) -> dict[str, Any] | None:
        return self.call("POST", "/v1/tick", {}, safe=True)


STORE_PORT = 3014


STORE_WAITED_TIMEOUT = 15  # s one store call of a command someone waits on (status, land status): never retried


def store_unreachable_text(e: BaseException) -> str:
    """ONE LINE for a command the store did not answer in its bound: which store, through what, and the next step
    (2026-11-26: `status` and `land status` hung past 90 s on a tunnel whose ssh was up and whose link was saturated)."""
    url = store_url() or default_store_url()
    return unreachable_line(url, url == default_store_url(), e)


def unreachable_line(url: str, is_default: bool, e: BaseException) -> str:
    """The unreachable-store line for the store at `url`; is_default: it is ci-runner's through the laptop's tunnel."""
    via = (" through the laptop's ssh tunnel to ci-runner's store (launchd net.bitcashier.forgejo-tunnel)"
           if is_default else "")
    return (f"agentctl: STORE UNREACHABLE: {url}{via} did not answer: {str(e)[:200]}; `agentctl env --check` says "
            f"whether the tunnel is up but unresponsive")


DEFAULT_STORE_URL = f"http://localhost:{STORE_PORT}"  # ci-runner's store through the laptop's tunnel


def store_url() -> str | None:
    """The store a sync process uses: $AGENTCTL_STORE_URL, else the one `agentctl store use URL` wrote (state root's
    store.url, so every agentctl process -- agents' `land` and `red claim` included -- agrees), else ci-runner's through
    the tunnel. None on the server: its database is in-process."""
    if host_role() == "server":
        return None
    return knob_store_url() or stored_or_default_url()


def stored_or_default_url() -> str:
    """The store `agentctl store use URL` wrote, else ci-runner's through the tunnel."""
    return read_text_or(state_root("store.url"), "").strip() or default_store_url()


def default_store_url() -> str:
    """ci-runner's store through the tunnel; $AGENTCTL_STORE_DEFAULT_URL overrides (the tests: a closed port)."""
    return env_text("AGENTCTL_STORE_DEFAULT_URL") or DEFAULT_STORE_URL
