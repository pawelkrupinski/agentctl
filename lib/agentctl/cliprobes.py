# agentctl, part `cliprobes`: the condition probes that read the machine, the network or CI, not the store (the composition root's first half of the registry; cliprobesstore holds the store-bound half)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Callable
from agentctl.machine import MachineProbe
from agentctl.ciruns import CiRuns
from agentctl.invariantinputs import InvariantInputs
from agentctl.recoveryprobes import probe_red_read, probe_route, probe_token, probe_tunnel
from agentctl.conditions import (
    probe_gate_read, probe_git_fetch, probe_http, probe_tcp, probe_waiting_ok, probe_workflow_green)
from agentctl.upkeepinvariants import probe_disk_free, probe_run_queue
from agentctl.redwaits import probe_quota_reset
from agentctl.invariants import probe_invariant
from agentctl.cloneheal import probe_clone_health


def environment_probes(now: Callable[[], float], machine: MachineProbe, runs: CiRuns, inputs: InvariantInputs) -> list[Any]:
    """The probes of the machine, the network and CI: the machine's disk and run queue, the quota reset (which reads CI
    runs), the watchdog's invariants (their inputs bound in), and the plain
    network, token and CI checks."""
    return [partial(probe_disk_free, machine=machine), partial(probe_run_queue, machine=machine),
            partial(probe_quota_reset, runs=runs), partial(probe_invariant, inputs=inputs), probe_waiting_ok, partial(probe_workflow_green, now=now), probe_http, probe_tcp,
            probe_route, probe_tunnel, partial(probe_gate_read, now=now), probe_token, probe_git_fetch, probe_clone_health, probe_red_read]
