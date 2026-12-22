# agentctl, part `cliregistry`: the process's ConditionRegistry: every probe and the recovery actions
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.clock import Clock
from agentctl.conditionregistry import ConditionRegistry
from agentctl.ciruns import CiRuns
from agentctl.invariantinputs import InvariantInputs
from agentctl.machine import MachineProbe
from agentctl.recovery import recover_clear_flag, recover_clear_hold, recover_tunnel_reset
from agentctl.cliprobes import environment_probes
from agentctl.cliprobesstore import store_probes
from agentctl.ports import SleepSource


def condition_registry(clock: Clock, store: Any, machine: MachineProbe, runs: CiRuns, inputs: InvariantInputs,
                       sleeps: SleepSource) -> ConditionRegistry:
    """The process's ConditionRegistry: every probe (the machine's and network's, then the store-bound ones with the
    process's store and clock bound in), and the recovery actions."""
    return ConditionRegistry(
        environment_probes(clock.time, machine, runs, inputs) + store_probes(clock, store, sleeps),
        {"clear_hold": recover_clear_hold, "tunnel_reset": recover_tunnel_reset, "clear_flag": recover_clear_flag})
