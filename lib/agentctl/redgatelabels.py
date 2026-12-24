# agentctl, part `redgatelabels`: how the gate's red workflow reads on a red: its run, its label, whether a red is the gate's own
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, cast
from agentctl.cistate import snapshot_gate_reds
from agentctl.fixerblockers import short_flow
from agentctl.runsigs import run_names
from agentctl.redrecord import red_names


# -- how a red reads (ci-why, the status line, `red status`): its state, holder or offer, deadline. Never NOBODY.
def gate_red_runs() -> list[tuple[str, dict[str, Any]]]:
    """[(workflow name, decided run)] of the gate's red workflow(s) in the snapshot."""
    return [(cast(str, g.get("name")), g["decided"]) for g in snapshot_gate_reds()]


def gate_red_now_label():
    """'convergence #2473' for the gate's red workflow(s) in the snapshot, else None."""
    return _label_of(gate_red_runs())


def _label_of(runs: list[tuple[str, dict[str, Any]]]) -> str | None:
    return ", ".join(f"{short_flow(n)} #{dd.get('number')}" for n, dd in runs) or None


def gate_own_red_label(d: dict[str, Any]) -> str | None:
    """'convergence #2550' when red d IS the gate's red (a run of the gate's red workflow carries its key), else None:
    its Fixes-Red fix lands on red (whichever run of the key it names), never blocked by that gate."""
    names = set(map(str, red_names(d)))
    own = [f"{short_flow(n)} #{dd.get('number')}" for n, dd in gate_red_runs()
           if n == d.get("workflow") and run_names(dd) & names]
    return ", ".join(own) or None
