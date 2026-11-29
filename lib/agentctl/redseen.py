# agentctl, part `redseen`: what is red now: one observation per key from the CI snapshot, stuck and unkicked runs,
# and everything red on main (red_observe) with main's own local-checks red (reds/local.json)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.core import print_error
from agentctl.ciwhy import gate_from_snap, gate_report_only, outside_from_snap
from agentctl.branchreds import branch_reds, entry_predicts
from agentctl.redunits import gate_red_units, local_units, red_obs_of_units, stuck_obs
from agentctl.redunkicked import unkicked_obs


def predict_units(o_r, snap):
    """Red units for the branch reds that PREDICT MAIN RED: gate reds (claimed, RED UNCLAIMED, dispatched) before main
    fails. Their signatures are the run's: main failing the same way later is the same red."""
    units = []
    for e in branch_reds(snap):
        if not entry_predicts(e):
            continue
        run = dict(e["run"], headBranch=e["branch"], workflowName=e["workflow"])
        for u in gate_red_units(o_r, [(e["workflow"], run, [run], True)]):
            u["predicts"] = e["branch"]
            units.append(u)
    return units


def red_observe(o_r, repo, snap, *, ctx):
    """{key: observation} of everything red on main now: the gate, every other workflow (its newest decided run, audit
    #7), main's local checks, the branch runs that predict main red, and the stuck runs (audit #8). A report-only gate
    run's reds (gate_report_only) are outside the gate's."""
    gate, outside, mine = gate_from_snap(snap, runs=ctx.runs), outside_from_snap(snap, runs=ctx.runs), ctx.runs.main_runs_of(snap["repo"])
    rows = [(n, d, mine.gate.get(n, []), not gate_report_only(o_r, n, d, runs=ctx.runs, missing_row_said=ctx.caches.missing_row_said)[0]) for n, d, _nw, _s in gate]
    others = [(n, r, mine.outside.get(n, []), False) for n, r, _s, _c in outside]
    units = gate_red_units(o_r, rows, others) + local_units(repo) + predict_units(o_r, snap)
    obs = red_obs_of_units(units)
    obs.update(stuck_obs(snap))
    try:
        obs.update(unkicked_obs(o_r, repo, snap))
    except (Exception, SystemExit) as e:
        print_error(f"red: could not tell whether the convergence was kicked ({str(e)[:120]})")
    return obs


