# agentctl, part `invariantinputs`: what every invariant is checked with: the watchdog's clock and store and the dependencies its invariants read
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass
from typing import Any
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink
from agentctl.caches import MainLooks


@dataclass(frozen=True)
class InvariantInputs:
    """What every invariant is checked with, made once by cli (the composition root) for the process: the watchdog's
    clock and store, the machine probe, the CI reader, the memos (the context's caches) and the inbox writer its invariants read. Each
    INVARIANTS entry hands its invariant the ones it reads, one parameter each."""
    clock: Clock
    store: Any
    machine: MachineProbe
    runs: CiRuns
    tick_facts: dict[str, Any]
    landed_looked: dict[str, float]
    link_reads: dict[Any, Any]
    looks: MainLooks
    production: dict[str, bool]
    identity_known: dict[Any, Any]
    inbox: InboxSink
