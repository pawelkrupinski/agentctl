# agentctl, part `invariants`: the watchdog's invariants (design §10): each a check of the state the reconciler must converge to, a violation a condition
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.invariantinputs import InvariantInputs
from agentctl.invariantmachine import MACHINE_INVARIANTS
from agentctl.invariantreds import RED_INVARIANTS
from agentctl.invariantduties import DUTY_INVARIANTS


# EVERY INVARIANT IS CHECKED AS fn(inputs) (InvariantInputs): ONE signature for the table; each part of the watchdog's
# invariants (the machine's, the reds', the duties') binds its own invariants' parameters and a new one is its part's entry
INVARIANTS: dict[str, Callable[[InvariantInputs], Any]] = {**MACHINE_INVARIANTS, **RED_INVARIANTS, **DUTY_INVARIANTS}


def probe_invariant(a: dict[str, Any], inputs: InvariantInputs) -> Any:
    """The `invariant` probe (cli wires it with the process's inputs): invariant a["id"] checked."""
    return INVARIANTS[a["id"]](inputs)
