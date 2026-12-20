# agentctl, part `tunnelunresponsive`: WU: the store tunnel accepts connections but the store has not answered
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.answer import CannotTell
from agentctl.core import host_role
from agentctl.cistate import state_read
from agentctl.tunnel import tunnel_ports
from agentctl.storestate import port_open
from agentctl.netwatch import TUNNEL_LABEL


WU_MAX = 300  # s the store may go unanswered through a tunnel that accepts connections before WU says so


def inv_wu(clock: Any, st: Any, listening: Any = None) -> tuple[Any, str]:
    """WU (the sync role): THE STORE TUNNEL IS UP BUT UNRESPONSIVE -- localhost's store port accepts a connection, yet the
    store has not answered the sync's reads for over WU_MAX (state.json's store_error, kept from the first failed read
    until one answers). 2026-11-26 16:54Z: the tunnel's ssh was alive and listening for 90+ min while every request
    timed out (a 40 KB/s uplink, each sync read 4 MB of decided changes); the tunnel probe called it NETWORK and
    nothing was raised, and `status` and `land status` hung. A closed port is the tunnel watch's (a kickstart), not WU's."""
    if host_role() != "sync":
        return True, "no tunnel here (the server)"
    port = tunnel_ports()[0][0]
    if not (listening or port_open)(port):
        raise CannotTell(f"the tunnel (localhost:{port}) is not listening: the tunnel watch's to restart")
    se = state_read().get("store_error") or {}
    since = float(se.get("since") or 0)
    if not since or clock.time() - since <= WU_MAX:
        return True, f"the store answers through the tunnel (localhost:{port})"
    return False, (f"the store tunnel (localhost:{port}) accepts connections but the store has not answered for "
                   f"{int((clock.time() - since) // 60)} min ({str(se.get('why'))[:120]}): a saturated or lossy uplink, "
                   f"or a wedged forward -- `agentctl env --check`; `launchctl kickstart -k gui/$(id -u)/{TUNNEL_LABEL}`")
