# agentctl, part `outsideflows`: the workflows outside the gate: their runs, their history and timeout bounds, a stuck run, the outside reds
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.ciruns import CiRuns
from agentctl.core import print_error, git, remote
from agentctl.forge import RED_CONCLUSIONS
from agentctl.repos import scan_repo_for
from agentctl.workflows import BOUND_JOBS, GITHUB_JOB_TIMEOUT, JobBlock, scan_jobs
from agentctl.gating import FlowMeta, blank_flow_meta, flow_meta, main_workflow_files
from agentctl.redrepos import red_gate_flows
from agentctl.ciwhy import red_streak



OUTSIDE_FLOW_RECHECK = 1800  # a workflow outside the newest-200 window is listed on its own this often (audit #7)




def stuck_history(o_r: str, name: str, runs: CiRuns) -> list[dict[str, Any]]:
    """The workflow's own last 30 finished runs on main (stuck_limit's, for a workflow the newest-200 list holds too few
    of): listed at most every OUTSIDE_FLOW_RECHECK; [] when its file is unknown or the list fails."""
    wfile = main_workflow_files(o_r).get(name)
    if not wfile:
        return []
    try:
        # listing: samples of a workflow's run lengths (the stuck limit); fewer samples widen it, never narrow it
        return runs.main_runs(o_r, wfile, 30, status="completed", fresh_for=OUTSIDE_FLOW_RECHECK)
    except (Exception, SystemExit) as e:
        print_error(f"stuck limit: could not list {wfile} ({str(e)[:120]})")
        return runs.last_listed(o_r, wfile, 30, "completed") or []


JOB_BOUND_LINE = re.compile(r"^\s*timeout-minutes:[ \t]*(\d+)[ \t]*(?:#.*)?$")  # a trailing comment, as workflow_jobs reads it
JOB_USES_LINE = re.compile(r"^\s*uses:")


def _job_bound(block: JobBlock) -> int:
    """One job's share of a run's length, in s: its own `timeout-minutes` (the last one), a reusable-workflow call
    (`uses:`, which takes none) 0, else GitHub's default."""
    bound = None
    for line in block.props:
        m = JOB_BOUND_LINE.match(line)
        if m:
            bound = int(m.group(1)) * 60
    if bound is not None:
        return bound
    return 0 if any(JOB_USES_LINE.match(line) for line in block.props) else GITHUB_JOB_TIMEOUT


def workflow_timeout_bound(txt: str) -> Any:
    """Seconds a run of this workflow file can take at most by its jobs' own `timeout-minutes` (summed: jobs may run
    one after another). A job setting none counts GitHub's 360-minute default (review 2026-11-07: it counted 0 beside
    a job that set one); a reusable-workflow call (`uses:`, which takes none) counts 0. None without a jobs section."""
    jobs = scan_jobs(txt, BOUND_JOBS)
    if jobs is None:
        return None
    return sum(map(_job_bound, jobs)) or GITHUB_JOB_TIMEOUT


def stuck_timeout(o_r: str, name: str, bounds: dict[tuple[str, str], int | None]) -> int | None:
    """workflow_timeout_bound of the workflow's file on origin/main (`bounds`: the process's memo per main sha and path,
    caches.Caches.flow_bounds), or None."""
    repo = scan_repo_for(o_r)
    path = main_flow_meta(o_r)["paths"].get(name)
    if not repo or not path:
        return None
    main = git(repo, "rev-parse", f"refs/remotes/{remote()}/main", check=False).stdout.strip()
    if (main, path) not in bounds:
        if len(bounds) > 200:
            bounds.clear()
        txt = git(repo, "show", f"{main}:{path}", check=False).stdout
        bounds[(main, path)] = workflow_timeout_bound(txt) if txt else None
    return bounds[(main, path)]


def main_flow_meta(o_r: str) -> FlowMeta:
    """main_workflow_files' by-products for origin/main: callable-only names, each name's path, each file's callers."""
    main_workflow_files(o_r)
    return next(iter(flow_meta.values()), blank_flow_meta())


def main_callable_flows(o_r: str) -> set[str]:
    """The workflows on origin/main whose only trigger is workflow_call: they never run on their own, so no newer run
    of theirs can ever clear a red run of theirs on main (red_callable_evidence does)."""
    return main_flow_meta(o_r)["callable"]


def main_scheduled_flows(o_r: str) -> dict[str, str]:
    """{name: file} of the workflows on origin/main a cron or the external scheduler runs (scheduledhealth.py)."""
    files = main_workflow_files(o_r)
    return {name: files[name] for name in main_flow_meta(o_r)["scheduled"] if name in files}


def _own_runs(o_r: Any, wfile: str, runs: Any) -> Any:
    """The workflow file's own newest 30 runs on main, listed at most every OUTSIDE_FLOW_RECHECK ([] when the list fails)."""
    try:
        # listing: the workflow's own newest 30, read because the cross-workflow 200 left it out
        return runs.main_runs(o_r, wfile, 30, fresh_for=OUTSIDE_FLOW_RECHECK)
    except Exception as e:  # this workflow unread this time: the others stand
        print_error(f"outside the gate: could not list {wfile} ({str(e)[:120]})")
        return runs.last_listed(o_r, wfile, 30) or []


def _outside_runs(o_r: Any, gated: set[str], *, runs: Any) -> dict[str, list[Any]]:
    """{workflow: its runs on main, newest first} of every workflow file on main: the newest 200 runs grouped, the files
    missing from them (and not gated) listed on their own."""
    # listing: the newest 200 across workflows; a workflow absent from it is listed on its own below
    newest = runs.recent_main(o_r, 200)
    lists: dict[str, list[Any]] = {}
    for r in newest:
        if r.get("workflowName"):
            lists.setdefault(r["workflowName"], []).append(r)
    for name, wfile in main_workflow_files(o_r).items():
        if name in lists or name in gated:
            continue
        mine = _own_runs(o_r, wfile, runs)
        if mine:
            lists[name] = mine
    return lists


def outside_gate(o_r: Any, *, runs: CiRuns) -> Any:
    """[(workflow, newest decided run, since, count)] for each workflow on main OUTSIDE the gate whose newest decided
    run is red: not blocking a push, but red, and for how long (the owner, 2026-10-27: a red nobody is shown is a red
    that gets ignored). EVERY workflow file on main is read (audit #7): those in the newest 200 runs from that list,
    the others listed on their own (at most every OUTSIDE_FLOW_RECHECK)."""
    gated = {n for n, _ in red_gate_flows(o_r)}
    out = []
    for name, mine in _outside_runs(o_r, gated, runs=runs).items():
        if name in gated:
            continue
        runs.main_runs_of(o_r).outside[name] = mine
        since, count = red_streak(mine)
        if count:
            decided = next(r for r in mine if r.get("status") == "completed" and r.get("conclusion") in RED_CONCLUSIONS)
            out.append((name, decided, since, count))
    return sorted(out, key=lambda x: str(x[2]))
