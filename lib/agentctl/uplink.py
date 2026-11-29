# agentctl, part `uplink`: the laptop's own uplink: its packet loss to the internet, and the NETWORK note on the status line
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
import subprocess
from agentctl.procrunner import process_runner
from agentctl.cistate import state_read, state_update


# Packet loss to the internet at or above which the laptop's own uplink, not the tunnel, is the fault: ONE lost ping of
# the 10. 2026-11-17 (and 11-16): a phone hotspot losing 15-20% kept every request through the tunnel timing out,
# yet each sample under the old 20% bound kicked the tunnel (11 kicks, launchd runs=260): every kick dropped all
# in-flight requests and a fresh jump+ssh handshake over the same lossy link took longer than the next probe.
# Once a NETWORK outage is open it stays one until a sample is clean (UPLINK_LOSS_CLEAR): no kick on a dip.
UPLINK_LOSS_MAX = 0.1


UPLINK_LOSS_CLEAR = 0.0


def uplink_loss():
    """Packet loss (0..1) from the laptop to 1.1.1.1 over 10 pings; 1.0 when ping fails outright."""
    try:
        out = process_runner().run(["ping", "-c", "10", "-i", "0.2", "-t", "5", "1.1.1.1"], capture_output=True, text=True,
                             timeout=15).stdout
        m = re.search(r"([\d.]+)% packet loss", out)
        return float(m.group(1)) / 100 if m else 1.0
    except (OSError, subprocess.SubprocessError):
        return 1.0


def clear_network_note() -> None:
    """Drop the status line's NETWORK note, when one is set."""
    if (state_read().get("network") or {}).get("at"):
        state_update(network=None)


def note_network(loss: float, at: float, tunnel: str) -> None:
    """Say on the status line that the uplink's loss, not the tunnel, is the fault: NETWORK, not a bare UNREAD."""
    state_update(network={"loss": loss, "at": at, "tunnel": tunnel})
