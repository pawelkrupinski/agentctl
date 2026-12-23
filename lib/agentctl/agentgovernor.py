# agentctl, part `agentgovernor`: the governor asked before a governed agent session starts: an `agent` ticket without waiting, released at once
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE EXCEPTION REVIEWER (2026-12-07) is a Sonnet session the escalation dispatcher starts on the laptop; it asks the
# governor like every other agent work does (`agentctl gov`: memory and cores, the starved hysteresis) before it starts,
# and a refusal leaves the offer waiting for the next tick. The session is a detached `claude --bg`, so what the
# governor decides here is whether to START it: the ticket is released at once.

from agentctl.gov import LeaseBeat, gov_admit
from agentctl.govbudget import GOV_MEM_GB
from agentctl.machine import MachineProbe
from agentctl.ports import TimeSource


class GovernorAdmission:
    """ports.AgentGovernor over the real governor, on this laptop's `machine`, renewing the process's `leases` while it
    asks."""

    def __init__(self, machine: MachineProbe, leases: LeaseBeat, clock: TimeSource):
        self.machine, self.leases, self.clock = machine, leases, clock

    def hold(self, label: str) -> str | None:
        try:
            ticket = gov_admit("agent", GOV_MEM_GB["agent"], label, kind="agent", wait=False, machine=self.machine, leases=self.leases, clock=self.clock)
        except OSError as e:
            return f"the governor could not be asked ({e}): {label} does not start"
        if ticket is None:
            return f"the governor does not admit an agent session now (the laptop is starved or full): {label} waits"
        ticket.release()
        return None
