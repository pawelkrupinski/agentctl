# agentctl, part `shiplag`: THE SHIPPING LAG NOTE -- how long events have waited for VictoriaLogs and why, written by every ship call, read by `agentctl status`, which warns once a backlog stands for hours
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's only.
#
# Shipping needs the write token (checkvlhttp.py: HTTPS to logs.kinowo.net, no ssh) or, failing that, a live ssh master to
# monitoring-1 (checkvlssh.py: a fresh ssh is a Touch ID prompt, so never made by a tool). With neither, nothing ships and,
# before this note, nothing said so: the 2026-12-03 board stayed empty while `analyze` printed "0 shipped".

from typing import Any, Optional, Protocol

LAG_ALERT_HOURS = 6.0


class ShipLag(Protocol):
    """What the status page reads to say shipping is behind: {last_ok, behind_since, pending, reason} (empty before any call)."""

    def read(self) -> dict[str, Any]: ...

    def write(self, state: dict[str, Any]) -> None: ...


class InMemoryShipLag:
    def __init__(self) -> None:
        self.state: dict[str, Any] = {}

    def read(self) -> dict[str, Any]:
        return dict(self.state)

    def write(self, state: dict[str, Any]) -> None:
        self.state = dict(state)


def lag_state(prev: dict[str, Any], pending: int, now: float, reason: str) -> dict[str, Any]:
    """The lag note after a call: nothing pending clears it (last_ok = now); otherwise it keeps counting from when it began
    (the last success, else the first call that found events waiting)."""
    if not pending:
        return {"last_ok": now, "behind_since": None, "pending": 0, "reason": ""}
    return {"last_ok": prev.get("last_ok"), "pending": pending, "reason": reason,
            "behind_since": prev.get("behind_since") or prev.get("last_ok") or now}


def lag_warning(state: dict[str, Any], now: float, hours: float = LAG_ALERT_HOURS) -> Optional[str]:
    """The status page's line when events have waited for VictoriaLogs more than `hours`; None while shipping keeps up."""
    since = state.get("behind_since")
    if not state.get("pending") or since is None or now - float(since) < hours * 3600:
        return None
    return (f"SHIPPING BEHIND: {state['pending']} event(s) not in VictoriaLogs for {(now - float(since)) / 3600:.0f} h "
            f"({state.get('reason') or 'unknown'}); unlock the vault (`secrets unlock movies`: AGENTCTL_VL_TOKEN) or open the ssh master with `ssh -fN monitoring-1` (one Touch ID), then run `agentctl analyze --type check`")
