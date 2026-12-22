# agentctl, part `tunnelunresponsive`: WU: the store tunnel accepts connections but the store has not answered
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.answer import CannotTell
from agentctl.core import host_role
from agentctl.cistate import state_read
from agentctl.statefile import read_json_file
from agentctl.tunnel import tunnel_ports, tunnel_state_path
from agentctl.storestate import port_open
from agentctl.tunnelheal import TUNNEL_KICK_MIN_GAP, TUNNEL_RESTORE_WAIT


WU_MAX = 300  # s the store may go unanswered through a tunnel that accepts connections before WU says so


WU_HEALING = TUNNEL_KICK_MIN_GAP + TUNNEL_RESTORE_WAIT  # s since the tunnel watch's last kick: it is still healing


def inv_wu(clock: Any, st: Any, listening: Any = None) -> tuple[Any, str]:
    """WU (the sync role): THE STORE TUNNEL IS UP BUT UNRESPONSIVE -- localhost's store port accepts a connection, yet the
    store has not answered the sync's reads for over WU_MAX (state.json's store_error, kept from the first failed read
    until one answers). 2026-11-26 16:54Z: the tunnel's ssh was alive and listening for 90+ min while every request
    timed out (a 40 KB/s uplink, each sync read 4 MB of decided changes); the tunnel probe called it NETWORK and
    nothing was raised, and `status` and `land status` hung. A closed port is the tunnel watch's (a kickstart), not WU's.
    Nor is an outage the tunnel watch is healing (2026-12-22): it restarts the tunnel itself (tunnelheal) and tells the
    owner when its restarts do not help, so WU says only that the self-heal is not acting -- no kick for WU_HEALING s."""
    if host_role() != "sync":
        return True, "no tunnel here (the server)"
    port = tunnel_ports()[0][0]
    if not (listening or port_open)(port):
        raise CannotTell(f"the tunnel (localhost:{port}) is not listening: the tunnel watch's to restart")
    kicks = list(read_json_file(tunnel_state_path()).get("kicks") or [])
    return wu_verdict(state_read().get("store_error") or {}, kicks, clock.time(), port)


def wu_verdict(se: dict[str, Any], kicks: list[float], now: float, port: int) -> tuple[bool, str]:
    """WU's verdict over what it read: the store's last failed read (store_error), the tunnel watch's kicks of this
    outage, the time."""
    since = float(se.get("since") or 0)
    if not since or now - since <= WU_MAX:
        return True, f"the store answers through the tunnel (localhost:{port})"
    silent = int((now - since) // 60)
    if kicks and now - kicks[-1] <= WU_HEALING:
        return True, (f"the store has not answered for {silent} min; the tunnel watch is restarting the tunnel "
                      f"({len(kicks)} kicks, the last {int(now - kicks[-1])} s ago)")
    return False, (f"the store tunnel (localhost:{port}) accepts connections but the store has not answered for "
                   f"{silent} min ({str(se.get('why'))[:120]}) and the tunnel watch has not restarted the tunnel in "
                   f"{int(WU_HEALING // 60)} min: the processor's tunnel probe is not running (W5), or the uplink is "
                   f"lossy (a NETWORK note) -- `agentctl env --check`")
