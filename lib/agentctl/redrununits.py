# agentctl, part `redrununits`: the units of one red run, for claim, dispatch or block by run: main's local checks, or a gate run's failed jobs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.workflows import LOCAL_FLOW
from agentctl.ports import RunsReader
from agentctl.repos import scan_repo_for
from agentctl.forge import RED_CONCLUSIONS
from agentctl.redrepos import red_gate_flows
from agentctl.runsigs import run_sigs
from agentctl.redunits import local_units, red_units
from agentctl.runresolve import resolve_run


def red_run_units(o_r: str, n: Any, *, runs: RunsReader, now: float) -> tuple[Any, Any, list[Any]]:
    """The units of one red run (for claim / dispatch / block by run); `local`: main's own local-checks red."""
    if str(n) == "local":
        us = local_units(scan_repo_for(o_r), now)
        return LOCAL_FLOW, (us[0]["run"] if us else {"number": "local"}), us
    name, r = resolve_run(o_r, n, runs=runs)
    if r is None:
        return name, None, []
    if r.get("status") == "completed" and r.get("conclusion") in RED_CONCLUSIONS:
        workflow = name or ""
        listed = runs.main_runs_of(o_r).runs_of(workflow) or [r]
        gate = name in {g for g, _ in red_gate_flows(o_r)}
        try:
            sigs = run_sigs(o_r, r, workflow, now)
        except (Exception, SystemExit):
            sigs = []
        return name, r, red_units(o_r, workflow, r, listed, sigs, gate, now=now)
    return name, r, []
