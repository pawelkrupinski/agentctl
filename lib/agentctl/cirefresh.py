# agentctl, part `cirefresh`: the CI-state snapshot's refresh: the outside and branch snapshots and the newest decided run of each gate workflow
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import gated_repo, scan_repo_for
from agentctl.forge import is_cancelled
from agentctl.cistate import ci_state_write, state_read
from agentctl.ports import TimeSource
from agentctl.ciwhy import NO_VERDICT_FLOWS, gate_runs, gate_snap_rows, run_no_verdict
from agentctl.outsideflows import main_callable_flows, outside_gate
from agentctl.stuckruns import stuck_runs
from agentctl.branches import branch_state
from agentctl.ciruns import CiRuns
from agentctl.caches import MainLooks


def ci_state_refresh(o_r: str, write: bool = True, store: Any = None, *, clock: TimeSource, flow_bounds: dict[Any, Any],
                     runs: CiRuns, looks: MainLooks) -> dict[str, Any]:
    """Read the gate and every other workflow on main once, write the snapshot (unless write=False: ci_state_write
    later), return it. Raises when the gate cannot be read (nothing is written: the old snapshot ages out). store: the
    change items a check/ branch run's owner is read from (none: matched by the worktree holding its commit)."""
    gate = gate_runs(o_r, runs=runs)
    snap: dict[str, Any] = {"at": clock.time(), "repo": o_r, "outside_error": None, "outside": [],
            "gate": gate_snap_rows(o_r, gate, runs=runs)}
    if gated_repo(o_r):
        snap.update(outside_snap(o_r, runs=runs))
        snap["callable_only"] = sorted(main_callable_flows(o_r))  # their reds wait for red_callable_evidence
    snap.update(branches_snap(o_r, store, runs=runs, looks=looks))
    snap["latest"] = latest_decided(o_r, runs=runs)
    snap["stuck"] = stuck_runs({**runs.main_runs_of(o_r).outside, **runs.main_runs_of(o_r).gate}, clock.time(), o_r=o_r, clock=clock, flow_bounds=flow_bounds, runs=runs)  # audit #8: undecided far past their workflow's p90
    if write:
        ci_state_write(snap)
    return snap


def outside_snap(o_r: str, *, runs: CiRuns) -> dict[str, Any]:
    try:
        return {"outside": [{"name": n, "decided": r, "since": since, "count": count, "runs": runs.main_runs_of(o_r).outside.get(n, [])}
                            for n, r, since, count in outside_gate(o_r, runs=runs)]}
    except Exception as e:
        return {"outside_error": str(e)[:200]}


def _branches_of(state: dict[str, Any]) -> list[Any]:
    return (state.get("ci") or {}).get("branches") or []


def branches_snap(o_r: str, store: Any, *, runs: CiRuns, looks: MainLooks) -> dict[str, Any]:
    """The branch runs: measure/*, check/*, red fixers' and every recorded dispatch's (after the main lists)."""
    try:
        prev = _branches_of(state_read())
        return {"branches": branch_state(o_r, scan_repo_for(o_r), store, prev, runs=runs, looks=looks)}
    except (Exception, SystemExit) as e:
        return {"branches_error": str(e)[:200]}


def latest_decided(o_r: str, *, runs: CiRuns) -> dict[str, Any]:
    """Each workflow's newest decided run on main: what workflow_green probes read."""
    latest = {}
    for name, listed in list(runs.main_runs_of(o_r).outside.items()) + list(runs.main_runs_of(o_r).gate.items()):
        d = next((r for r in listed if decided_on_main(o_r, name, r, runs)), None)
        if d:
            latest[name] = {k: d.get(k) for k in ("number", "databaseId", "conclusion", "headSha", "updatedAt")}
    return latest


def decided_on_main(o_r: str, name: str, r: dict[str, Any], runs: Any) -> bool:
    return r.get("status") == "completed" and not is_cancelled(r) and not (name in NO_VERDICT_FLOWS and run_no_verdict(o_r, r, runs=runs))
