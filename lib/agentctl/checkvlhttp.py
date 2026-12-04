# agentctl, part `checkvlhttp`: THE LOG STORE'S WRITE DOOR -- events posted over HTTPS with a bearer token to the fleet's VictoriaLogs (logs.kinowo.net, POST /insert/jsonline only), reads left to the ssh leaf
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# The owner (2026-12-04, option 2): shipping must not depend on a laptop ssh connection (a fresh ssh is a Touch ID prompt, so with
# no master up nothing shipped and 3,176 events sat on 2026-12-03). monitoring-1's Caddy admits ONE method+path on ONE static token
# (infra: fleet.publicProxy bearerGatedRequests, sops `agentctl-vl/token`, the vault's movies AGENTCTL_VL_TOKEN): the token buys inserting
# and nothing else, so reads stay behind Google and still ride the ssh master (SshLogStore).

import json
import urllib.error
import urllib.request
from typing import Any, Callable, Optional
from agentctl.checkvlssh import INSERT_PARAMS, SshLogStore

DEFAULT_URL = "https://logs.kinowo.net"
ATTEMPTS = 3
BACKOFF_S = 2.0
RETRY_STATUS = (408, 425, 429)
FINAL = "!"

Post = Callable[[str, bytes, dict[str, str]], int]  # url, body, headers -> HTTP status; an unreachable host raises OSError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer, never followed: logs.kinowo.net sends an unadmitted POST to Google's sign-in, whose 200 page
    would read as a stored batch."""

    def redirect_request(self, req: Any, fp: Any, code: Any, msg: Any, headers: Any, newurl: Any) -> None:
        return None


def urllib_post(url: str, body: bytes, headers: dict[str, str]) -> int:
    """The network leaf: one POST, its status (an HTTP error or redirect status is returned, not raised or followed)."""
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=60) as r:
            r.read()
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    except urllib.error.URLError as e:
        raise OSError(f"unreachable: {e.reason}") from e


def retryable(status: int) -> bool:
    return status >= 500 or status in RETRY_STATUS


class HttpsInsertStore:
    """LogStore whose inserts go over HTTPS (`post`) and whose reads go to `reads` (the ssh store). A 5xx, a 429 or an
    unreachable host is tried again after a pause (`pause`, injected); a 401 or 403 is the token refused, raised at once with
    nothing posted twice (a post either stored the batch or did not: the caller notes keys only after `insert` returns).
    When every try fails and the ssh store has a live master, that posts the batch instead."""

    def __init__(self, post: Post, token: str, reads: Any, pause: Callable[[float], Any], url: str = DEFAULT_URL) -> None:
        self.post, self.token, self.reads, self.pause, self.url = post, token, reads, pause, url.rstrip("/")

    def available(self) -> bool:
        return bool(self.reads.available())

    def can_insert(self) -> bool:
        return True

    def down_reason(self) -> str:
        return ""

    def insert(self, lines: list[dict[str, Any]]) -> None:
        body = "\n".join(json.dumps(x, sort_keys=True) for x in lines).encode()
        headers = {"Content-Type": "application/stream+json", "Authorization": f"Bearer {self.token}"}
        last = ""
        for attempt in range(ATTEMPTS):
            if attempt:
                self.pause(BACKOFF_S * attempt)
            last = self._once(f"{self.url}/insert/jsonline?{INSERT_PARAMS}", body, headers)
            if not last:
                return
            if last.startswith(FINAL):
                last = last[len(FINAL):]
                break
        if self.reads.can_insert():  # the door is down or refuses us: a live ssh master still stores the batch
            self.reads.insert(lines)
            return
        raise OSError(f"insert failed: {last}")

    def _once(self, url: str, body: bytes, headers: dict[str, str]) -> str:
        """'' when stored, else why not (FINAL-prefixed: not worth another try, the rest is)."""
        try:
            status = self.post(url, body, headers)
        except OSError as e:
            return str(e)[:120]
        if 200 <= status < 300:
            return ""
        if retryable(status):
            return f"HTTP {status}"
        return f"{FINAL}HTTP {status}" + (" (token refused: is AGENTCTL_VL_TOKEN current?)" if status in (401, 403) else "")

    def events(self, records: tuple[str, ...], since: float) -> list[dict[str, Any]]:
        return list(self.reads.events(records, since))

    def query(self, logsql: str, since: float = 0.0) -> list[dict[str, Any]]:
        return list(self.reads.query(logsql, since))


KEYCHAIN_SERVICE = "agentctl-vl-token"
KEYCHAIN_ACCOUNT = "agentctl"


def keychain_vl_token(run: Callable[..., Any], platform: str) -> Optional[str]:
    """The token in the login keychain (generic password `agentctl-vl-token` / `agentctl`, stored without a Touch ID prompt so
    a background run can read it): `security ... -w` prints the value on stdout, never argv. None off macOS and when the item
    is absent or unreadable (silent: the vault is next)."""
    if platform != "darwin":
        return None
    r = run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT, "-w"], timeout=10)
    return str(r.stdout).strip() or None if r.returncode == 0 else None


def vl_token(env_token: str, *readers: Callable[[], Optional[str]]) -> Optional[str]:
    """The bearer token: the environment's (ci-runner's unit, `secrets run`), else the first of `readers` (the keychain's, then
    the vault's) that has one -- None when none does."""
    return env_token.strip() or next((t for t in ((read() or "").strip() for read in readers) if t), None)


def vl_store(run: Any, token: Optional[str], pause: Callable[[float], Any], url: str) -> Any:
    """The fleet's log store: the ssh master's (`run`), and with a `token` inserting over HTTPS at `url` (default the fleet's)."""
    reads = SshLogStore(run)
    return reads if token is None else HttpsInsertStore(urllib_post, token, reads, pause, url or DEFAULT_URL)


class DeferredLogStore:
    """A log store built on first use: the composition root hands one to every command, and the token lookup (a keychain
    subprocess, maybe the vault) belongs to the commands that actually read or ship, not to every startup."""

    def __init__(self, build: Callable[[], Any]) -> None:
        self.build, self.store = build, None

    def real(self) -> Any:
        if self.store is None:
            self.store = self.build()
        return self.store

    def available(self) -> bool:
        return bool(self.real().available())

    def can_insert(self) -> bool:
        return bool(self.real().can_insert())

    def down_reason(self) -> str:
        return str(self.real().down_reason())

    def insert(self, lines: list[dict[str, Any]]) -> None:
        self.real().insert(lines)

    def events(self, records: tuple[str, ...], since: float) -> list[dict[str, Any]]:
        return list(self.real().events(records, since))

    def query(self, logsql: str, since: float = 0.0) -> list[dict[str, Any]]:
        return list(self.real().query(logsql, since))
