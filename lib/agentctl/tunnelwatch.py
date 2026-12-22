# agentctl, part `tunnelwatch`: the tunnel's health probe, one cycle at a time: restored, down, kicked, escalated or the network's fault
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statefile import read_json_file, write_json_file
from agentctl.core import print_error
from agentctl.gating import mark_gate_dirty
from agentctl.conditions import run_probe
from agentctl.tunnel import store_failure, tunnel_ports, tunnel_probe, tunnel_state_path
from agentctl.tunnelheal import TunnelHeal, store_silent_for, tunnel_failing, tunnel_heal
from agentctl.recoveryprobes import probe_tunnel
from agentctl.netwatch import launchctl_kick, open_outage
from agentctl.uplink import UPLINK_LOSS_CLEAR, UPLINK_LOSS_MAX, clear_network_note, note_network, uplink_loss
from agentctl.ports import InboxSink


HEALED = {"fails": 0, "kicks": [], "escalated": False, "network": False}  # the state file of a tunnel that answers


class TunnelCycle:
    """One processor cycle of the tunnel's health: it answers (`healthy`), the laptop's own uplink is at fault
    (`network_fault`), or the tunnel is (tunnelheal.tunnel_heal decides: kick it, wait, or tell the owner). Failing is
    the probe failing twice in a row OR the store's own reads failing (state.json's store_error), which the probe's tiny
    answer got past on 2026-12-22. The tunnel's state file and state.json are read once; the state file is written back
    by whichever outcome changed it."""

    def __init__(self, store: Any, t: float, probe: Any, kick: Any, uplink: Any, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.store, self.t, self.probe, self.kick, self.uplink = store, t, probe, kick, uplink
        self.r: str
        self.r = (probe or tunnel_probe)()
        self.store_error = store_failure()
        self.st = read_json_file(tunnel_state_path())

    def run(self) -> str:
        self.st["fails"] = 0 if self.r == "ok" else self.st.get("fails", 0) + 1
        silent = store_silent_for(self.store_error, self.t)
        failing = tunnel_failing(self.st["fails"], silent)
        if self.r == "ok" and not failing:
            return self.healthy()
        loss = (self.uplink or (uplink_loss if self.probe is None else (lambda: 0.0)))()
        if loss >= UPLINK_LOSS_MAX or (self.st.get("network") and loss > UPLINK_LOSS_CLEAR):
            return self.network_fault(loss)
        clear_network_note()  # the uplink is fine: a dead forward is the tunnel's (the kick below)
        decision = tunnel_heal(failing, list(self.st.get("kicks") or []), bool(self.st.get("escalated")), self.t)
        did = {TunnelHeal.KICK: self.kickstart, TunnelHeal.NOTIFY: self.escalate}.get(decision, lambda: "down")()
        write_json_file(tunnel_state_path(), self.st)
        return did

    def healthy(self) -> str:
        """The tunnel and the store answer: 'restored' when it had been down (or blamed on the network), else 'ok'; its
        failures and kicks forgotten."""
        st = self.st
        was_down = bool(st.get("kicks") or st.get("network"))
        if was_down:
            print_error("the tunnel answers again: the gate is read at once")
            mark_gate_dirty()  # the status line leaves `gate UNREAD` at the next duties tick, not at the 45 s mark
        if st != HEALED:
            write_json_file(tunnel_state_path(), HEALED)
        clear_network_note()
        return "restored" if was_down else "ok"

    def network_fault(self, loss: float) -> str:
        """The uplink loses packets, so the tunnel's failure is the network's: one NETWORK note per outage, no kickstart."""
        st = self.st
        if not st.get("network"):
            msg = (f"NETWORK: the laptop's uplink loses {int(loss * 100)}% of packets to 1.1.1.1, so the tunnel (localhost:{tunnel_ports()[0][0]}) "
                   f"{self.why()}; not a tunnel fault, nothing to restart -- the gate reads come back with the network")
            print_error(msg)
            open_outage(self.store, "NETWORK", msg, run_probe(probe_tunnel), [("tunnel_reset", {})], key="tunnel",
                        command="tunnel", inbox=self.inbox)
        st.update(network=True, kicks=[], escalated=False)  # the kick/notify clock starts on a good uplink
        write_json_file(tunnel_state_path(), st)
        note_network(loss, self.t, self.r)  # the status line says NETWORK, not a bare UNREAD
        return "network"

    def why(self) -> str:
        """What fails, for the log and the owner: the probe's answer, or the store's own last failed read."""
        if self.r != "ok":
            return f"{self.r}s ({self.st.get('fails', 0)} probes in a row)"
        return f"answers its probe but the store's reads fail ({str((self.store_error or {}).get('why'))[:120]})"

    def kickstart(self) -> str:
        """Restart the tunnel (launchctl kickstart -k): this outage's kicks gain one."""
        kicks = list(self.st.get("kicks") or [])
        print_error(f"the tunnel {self.why()}; restarting it (kick {len(kicks) + 1} of this outage, at epoch {int(self.t)}: "
                    f"the processor's log and ssh's carry no time)")
        (self.kick or launchctl_kick)()
        self.st["kicks"] = kicks + [self.t]
        return "kicked"

    def escalate(self) -> str:
        """Tell the owner once: the kicks did not bring the store back. It says what was tried; the next step is not a
        restart (agentctl goes on restarting it every TUNNEL_KICK_MIN_GAP s) but the store or the path to it."""
        kicks = list(self.st.get("kicks") or [])
        port = tunnel_ports()[0][0]
        msg = (f"STALLED: the store does not answer through the tunnel (localhost:{port}): it {self.why()}. agentctl "
               f"restarted the tunnel {len(kicks)} times ({', '.join(f'{int((self.t - k) // 60)}' for k in kicks)} min ago) "
               f"and goes on every few minutes; the fault is past the "
               f"tunnel: ci-runner's store (`journalctl -u agentctl-store`) or the path to it (`agentctl env --check`)")
        open_outage(self.store, "STALLED", msg, run_probe(probe_tunnel), [("tunnel_reset", {})], key="tunnel-stalled",
                    command="tunnel", exit_code=2, inbox=self.inbox)
        self.st["escalated"] = True
        return "escalated"


def tunnel_watch(store: Any, now_: float, probe: Any = None, kick: Any = None, uplink: Any = None, *, inbox: InboxSink) -> str:
    """One processor cycle of the health probe. Returns what it did: ok, down, kicked, restored, escalated or network.
    A tunnel that fails while the laptop's own uplink loses packets is the network's fault: no kickstart (it only
    churns the tunnel), no STALLED escalation, one NETWORK note per outage. now_: the cycle's time."""
    return TunnelCycle(store, now_, probe, kick, uplink, inbox=inbox).run()
