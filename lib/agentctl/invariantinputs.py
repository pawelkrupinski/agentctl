# agentctl, part `invariantinputs`: what every invariant is checked with: the watchdog's clock and store and the process's context
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass
from typing import Any
from agentctl.clock import Clock
from agentctl.context import Context


@dataclass(frozen=True)
class InvariantInputs:
    """What every invariant is checked with, built once per check by probe_invariant: the watchdog's clock and store
    and the process's context (cli's, the composition root). Each INVARIANTS entry hands its invariant the
    dependencies it reads, one parameter each: the machine probe, a memo of the context's caches, the context itself
    for the three that read CI (W2, WR, WA)."""
    clock: Clock
    store: Any
    ctx: Context
