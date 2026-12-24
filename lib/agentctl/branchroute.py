# agentctl, part `branchroute`: a failed branch run routed to its owner's inbox: the BRANCH RED line, ci-why's section and the status line
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import datetime as dt
from agentctl.statefile import read_record, write_json
from agentctl.classify import NO_RED_KINDS
from agentctl.timefmt import iso_at
from agentctl.inbox import INBOX_TAIL
from agentctl.runowners import owner_text
from agentctl.runexplain import explain_run_jobs
from agentctl.runsigs import save_run_sigs
from agentctl.branchreds import routed_path
from agentctl.branchreds import entry_predicts
from agentctl.ports import BranchEntry, InboxSink, Snapshot
from agentctl.core import path_exists


BRANCH_ROUTE_MAX_AGE = 24 * 3600  # a failure first seen older than this is recorded, not routed (no flood on upgrade)


def branch_red_line(e: BranchEntry) -> str:
    r, rec = e["run"], e.get("owner")
    line = f"BRANCH RED: {e['workflow']} #{r.get('number')} on {e['branch']} → owner {owner_text(rec)}"
    if entry_predicts(e):
        line += f"; PREDICTS MAIN RED (its commit {str(e.get('base'))[:9]} is on main, main's inputs)"
    elif e.get("why"):
        line += f" ({e['why']})"
    rt = read_record(routed_path(r["databaseId"])) or {}
    if rt.get("blocks_promoting"):
        line += f"; blocks promoting recording {rt['blocks_promoting']}"
    return line


def branch_red_unrouted(e: BranchEntry, t: float) -> bool:
    """Whether this branch entry's red run is still to be routed. A run on a deleted branch is dropped silently (its
    owner finished with it); an orphan closed itself (settle_branch_reds), routed if it reopens; a run past the route
    window is recorded unrouted."""
    r = e["run"]
    if not e.get("red") or not e.get("alive") or path_exists(routed_path(r["databaseId"])) or e.get("orphan"):
        return False
    try:
        done = dt.datetime.fromisoformat(str(r.get("updatedAt")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        done = t
    if t - done > BRANCH_ROUTE_MAX_AGE and not e.get("reopened"):
        write_json(routed_path(r["databaseId"]), {"at": iso_at(t), "routed": False, "why": "older than the route window"})
        return False
    return True


def route_branch_red(o_r: str, e: BranchEntry, t: float, *, inbox: InboxSink) -> str:
    """Write the inbox entry of one failed branch run, ci-why's first error lines under it, its signatures saved."""
    r = e["run"]
    try:
        lines, _number, per_job = explain_run_jobs(o_r, dict(r, workflowName=e["workflow"]), 4)
        save_run_sigs(o_r, r, e["workflow"], per_job)
    except (Exception, SystemExit) as ex:
        lines, per_job = [f"  (could not read the run: {str(ex)[:160]})"], []
    kinds = {p[1] for p in per_job} - NO_RED_KINDS
    rec = {"at": iso_at(t), "routed": True, "infra": bool(kinds) and kinds <= {"infra"},
           "blocks_promoting": e.get("newer_recording") if "test" in kinds else None}
    write_json(routed_path(r["databaseId"]), rec)
    line = branch_red_line(e)
    tail = [l for l in lines if l.startswith("      ") or l.startswith("  [")][:INBOX_TAIL] or lines[:INBOX_TAIL]
    inbox.write("branch", line, [line], tail, 1, cwd=(e.get("owner") or {}).get("worktree"))
    return line


def route_branch_reds(o_r: str, snap: Snapshot | None, t: float, *, inbox: InboxSink) -> list[str]:
    """ONE inbox entry per failed branch run (BRANCH RED) whose branch still exists, with ci-why's first error lines;
    signatures saved, so a PREDICTS MAIN RED run is a red unit. Returns the lines written."""
    return [route_branch_red(o_r, e, t, inbox=inbox) for e in (snap or {}).get("branches") or [] if branch_red_unrouted(e, t)]


