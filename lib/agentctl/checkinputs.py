# agentctl, part `checkinputs`: what the check statistics read besides GitHub -- the laptop's precheck logs, each precheck as it ends, and the store's batch drift checks -- and where the events go
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any, Callable, Iterable, Optional
from agentctl.checkevents import LogStore, check_event, drift_red_event, ship
from agentctl.driftredstats import DRIFT_JOB, FIXED, drift_red_row
from agentctl.checklog import CheckLog, FileCheckLog, FileShipLag, FileShippedKeys, read_texts
from agentctl.checkvlhttp import DEFAULT_URL, HttpsInsertStore, urllib_post, vl_token
from agentctl.checkvlssh import SshLogStore
from agentctl.clock import Clock
from agentctl.storeknobs import knob_vl_token, knob_vl_url
from agentctl.storetoken import interactive_foreground, secrets_bin
from agentctl.checkrecord import CheckRec, precheck_records
from agentctl.core import host_role, run_cmd
from agentctl.statefile import note_failure

CHECK_PRECHECK_LOG = re.compile(r"^(?:agentctl-precheck-)?(\d{8}-\d{6}-.+?)(?:\.precheck)?\.(?:log|out)$")


def precheck_log_records(dirs: list[str], host: str) -> list[CheckRec]:
    """The records of every precheck log under `dirs`, each ending at its file's mtime; the same entry in two places is
    one (the records' keys)."""
    return texts_records(read_texts(dirs, CHECK_PRECHECK_LOG), host)


def texts_records(texts: list[tuple[str, str, float]], host: str) -> list[CheckRec]:
    """The records of (entry, precheck output, end) texts."""
    return [r for eid, text, end in texts for r in precheck_records(eid, text, end, host)]


def precheck_recorder(log: CheckLog, host: str) -> Callable[[str, str, float, str], Any]:
    """What landprecheck calls when a precheck ends (entry, its output, the end, the head): the steps appended to `log`."""
    return lambda eid, out, end, head: log.append(precheck_records(eid, out, end, host, head))


def vault_vl_token() -> Optional[str]:
    """The vault's movies AGENTCTL_VL_TOKEN, only where `secrets` may run (an interactive or agent-session command: it can
    prompt) and never through argv; None otherwise."""
    binary = secrets_bin()
    if not binary or not interactive_foreground():
        return None
    r = run_cmd([binary, "get", "movies", "AGENTCTL_VL_TOKEN"], timeout=20)
    return str(r.stdout) if r.returncode == 0 else None


def check_log_store(pause: Callable[[float], Any]) -> LogStore:
    """The fleet's VictoriaLogs (the composition root's): inserts over HTTPS with the write token when one is at hand
    ($AGENTCTL_VL_TOKEN, else the vault's), reads -- and inserts, with no token -- through the ssh master."""
    reads = SshLogStore(run_cmd)
    token = vl_token(knob_vl_token(), vault_vl_token)
    return reads if token is None else HttpsInsertStore(urllib_post, token, reads, pause, knob_vl_url() or DEFAULT_URL)


def local_precheck_recorder() -> Callable[[str, str, float, str], Any]:
    """precheck_recorder over this host's check log, and the new records shipped at once while the store is reachable
    (never a failure of the precheck: the log keeps them for the next sync)."""
    log, host, store, shipped, lag = FileCheckLog(), host_role(), check_log_store(Clock().sleep), FileShippedKeys(), FileShipLag()

    def record(eid: str, out: str, end: float, head: str) -> None:
        recs = precheck_records(eid, out, end, host, head)
        log.append(recs)
        try:
            ship([check_event(r) for r in recs], store, shipped, lag=lag, now=end)
        except Exception as e:
            note_failure("precheck events not shipped", e)
    return record


def drift_events(reds: Iterable[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    """One VictoriaLogs line per CLOSED drift red (an open one is shipped when it closes: its time to fix is then known)."""
    return [drift_red_event(drift_red_row(r, now), str(r["id"])) for r in reds
            if r["state"] in FIXED and (r.get("data") or {}).get("kind") != "infra"
            and any(DRIFT_JOB in j for j in (r.get("data") or {}).get("jobs") or [])]
