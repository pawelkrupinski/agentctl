# agentctl, part `checkvlssh`: THE LOG STORE'S LEAF -- VictoriaLogs on monitoring-1 reached through the shared ssh master (the adapter: the process and the network)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# The laptop has no route to the fleet's private 10.20.0.11:9428 and logs.kinowo.net publishes `/select` behind a Google
# login only, so reads and writes go through `ssh monitoring-1 curl` (the documented path: identity-investigation skill).
# WRITES PREFER HTTPS (checkvlhttp.HttpsInsertStore, chosen by checkinputs.check_log_store whenever a token is at hand); this
# leaf posts only as the fallback when none is, and always serves the reads.
# NEVER A FRESH AUTHENTICATION (the owner's rule: every Touch ID-gated ssh is a prompt): the store is `available` only while
# `ssh -O check` finds a live ControlMaster, and each call then rides it.

import json
import shlex
from typing import Any, Callable
from agentctl.timefmt import iso_at

INSERT_PARAMS = "_stream_fields=source,record&_time_field=_time&_msg_field=_msg"


class SshLogStore:
    """LogStore over `ssh <host> curl` against VictoriaLogs' HTTP API; `run` is core.run_cmd's shape (argv, input=, timeout=)."""

    def __init__(self, run: Callable[..., Any], host: str = "monitoring-1", base: str = "http://10.20.0.11:9428") -> None:
        self.run, self.host, self.base = run, host, base

    def _ssh(self, remote: list[str], body: str = "", timeout: float = 150) -> Any:
        return self.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", self.host, shlex.join(remote)],
                        input=body, timeout=timeout)

    def available(self) -> bool:
        return bool(self.run(["ssh", "-O", "check", self.host], timeout=10).returncode == 0)

    def can_insert(self) -> bool:
        return self.available()

    def down_reason(self) -> str:
        return "no live ssh master for monitoring-1 and no AGENTCTL_VL_TOKEN"

    def insert(self, lines: list[dict[str, Any]]) -> None:
        body = "\n".join(json.dumps(x, sort_keys=True) for x in lines)
        r = self._ssh(["curl", "-sS", "--fail", "-m", "120", "-X", "POST", "-H", "Content-Type: application/stream+json",
                       "--data-binary", "@-", f"{self.base}/insert/jsonline?{INSERT_PARAMS}"], body)
        if r.returncode != 0:
            raise OSError(f"insert failed ({r.returncode}): {str(r.stderr)[:160]}")

    def query(self, logsql: str, since: float = 0.0) -> list[dict[str, Any]]:
        args = ["curl", "-sS", "--fail", "-m", "120", f"{self.base}/select/logsql/query", "--data-urlencode", f"query={logsql}"]
        if since:
            args += ["--data-urlencode", f"start={iso_at(since)}"]
        r = self._ssh(args)
        if r.returncode != 0:
            raise OSError(f"query failed ({r.returncode}): {str(r.stderr)[:160]}")
        return [json.loads(x) for x in str(r.stdout).splitlines() if x.strip()]

    def events(self, records: tuple[str, ...], since: float) -> list[dict[str, Any]]:
        return self.query("source:agentctl record:(" + " OR ".join(records) + ")", since)
