# agentctl, part `netwatch`: the laptop's network watch: the default route's change, the tunnel's launchd agent and its kick, each outage a condition
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statemachines import StaleVersion
from agentctl.core import host_role, print_error
from agentctl.launchd import launchctl
from agentctl.store import StoreUnavailable
from agentctl.gating import mark_gate_dirty
from agentctl.conditions import ProbeResult, open_condition, run_probe
from agentctl.tunnel import default_route
from agentctl.recovery import recover_tunnel_reset
from agentctl.recoveryprobes import probe_route
from agentctl.ports import InboxSink, ItemStore


# The laptop tunnel's launchd agent and its log: names it got before Forgejo was switched off (infra's plist; it now
# carries only the agentctl store).
TUNNEL_LABEL = "net.bitcashier.forgejo-tunnel"


TUNNEL_LOG = "~/Library/Logs/forgejo-tunnel.log"


def has_tunnel():
    """The laptop reaches the agentctl store through its tunnel (a launchd agent); ci-runner directly, with nothing to kick."""
    return host_role() == "sync"


def launchctl_kick():
    """Kickstart the laptop's tunnel. Never on ci-runner (no launchctl there: it raised FileNotFoundError over
    the real error, after a pointless 15 s wait)."""
    if not has_tunnel():
        return
    r = launchctl("kickstart", "-k", f"gui/{os.getuid()}/{TUNNEL_LABEL}", timeout=30)  # $AGENTCTL_LAUNCHCTL: the tests'
    if r.returncode == 124:
        print_error(f"launchctl kickstart {TUNNEL_LABEL}: no answer in 30 s")


def open_outage(store: ItemStore, kind: str, text: str, probe: ProbeResult, on_recover: list[tuple[str, dict[str, Any]]], *,
                inbox: InboxSink, key: str | None = None, write_entry: bool = True, command: str = "recover",
                exit_code: int = 1):
    """open_condition for the laptop's own network or tunnel outage -- which is also the store's (ci-runner's, through
    the tunnel): its inbox entry and this host's state are written whether the store answers or not, so the watch's
    state moves on (one note per outage) instead of raising out of it every cycle. The status line says the rest
    (NETWORK, STORE UNREACHABLE)."""
    try:
        return open_condition(kind, text, probe, on_recover, key=key, write_entry=write_entry, command=command,
                              exit_code=exit_code, store=store, inbox=inbox)
    except StoreUnavailable as e:
        print_error(f"{kind}: the store did not answer, the condition is not recorded there ({str(e)[:120]})")
        return None


def network_watch(store: ItemStore, seen: dict[str, Any], route: Any = None, kick: Any = None, *, inbox: InboxSink) -> str:
    """React to the laptop's network changing (another Wi-Fi, a hotspot, back online): the tunnel's ssh rides the old
    route and would take ServerAlive's 30 s to notice, the gate line says UNREAD until the next read. A changed default
    route kickstarts the tunnel at once and marks the gate dirty. Returns 'changed', 'offline' or ''. seen: the
    process's memo of the route at the last look (Caches.route_seen: "route", None while offline; unseen before)."""
    r = (route or default_route)()
    prev, seen["route"] = seen.get("route", "unseen"), r

    if prev == "unseen" or r == prev:
        return ""
    if r is None:
        print_error(f"the network went away (was {prev[0]} via {prev[1]})")
        open_outage(store, "NETWORK", f"NETWORK: offline (no default route; was {prev[0]} via {prev[1]})", run_probe(probe_route),
                       [("tunnel_reset", {})], key="network-offline", write_entry=False, inbox=inbox)  # the kick: below, on the way back
        return "offline"
    print_error(f"the network {'is back' if prev is None else 'changed'} ({prev[0] if prev else '-'} via {prev[1] if prev else '-'} -> "
        f"{r[0]} via {r[1]}): "
        f"kickstarting {TUNNEL_LABEL}, the gate is read at once")
    (kick or launchctl_kick)()
    recover_tunnel_reset(None, {}, store)
    try:
        recovery_recheck_all(store)  # a new route: every open condition is probed again now, its backoff reset
    except StoreUnavailable as e:  # the tunnel is not back yet: the next tick's probes run on their own schedule
        print_error(f"the store did not answer the recheck ({str(e)[:120]})")
    mark_gate_dirty()
    return "changed"


def recovery_recheck_all(store: Any) -> None:
    """The network changed or came back: every open condition is probed at the next tick, backoff reset."""
    st = store
    for it in st.items("condition", ["open"]):
        try:
            st.update_item("condition", it["id"], it["version"], {"next_check": 0, "fails": 0})
        except StaleVersion:
            pass
