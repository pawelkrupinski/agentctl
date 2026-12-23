# agentctl, part `redtargets`: the red items a target names: a red key or a run, opened here when the tick has not seen it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import RED_PRIMARY, red_repo_of
from agentctl.redrepos import red_is_other
from agentctl.ports import RunsReader
from agentctl.redrecord import red_active, red_item_of_run, red_obs_for
from agentctl.redunits import red_obs_of_units
from agentctl.redopen import red_attach_obs, red_open
from agentctl.redrununits import red_run_units


# -- interactive: claim, beat, release
def red_targets(store: Any, o_r: Any, target: Any, create: Any = True, *, runs: RunsReader) -> Any:
    """The non-terminal red items a target names: a red key, or a run (number, id, or `local`); a run not yet seen by
    the tick is opened here (its observation), so a claim always has its item."""
    t = str(target).lstrip("#")
    active = red_active(store)
    if t in active:
        return [active[t]]
    # A RUN NUMBER is per repo: o_r's reds when it is another watched repo, else the primary's (as before 2026-10-30)
    mine = o_r if red_is_other(o_r) else RED_PRIMARY
    hits = [h for h in red_item_of_run(store, t) if red_repo_of(h["data"]) == mine]
    if hits or not create:
        return hits
    now = store.clock()
    _name, _r, units = red_run_units(o_r, t, runs=runs, now=now)
    out = []
    for key, ob in red_obs_for(o_r, red_obs_of_units(units)).items():
        it = active.get(key) or red_open(store, ob, None, now, o_r)
        out.append(red_attach_obs(store, it, ob))
    return out
