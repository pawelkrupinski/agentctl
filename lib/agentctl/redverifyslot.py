# agentctl, part `redverifyslot`: a scheduled fix's verification: the workflow's next slot, when its run should have decided, the run on its way, the wait for it and the missed deadline
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.timefmt import hhmmz, iso_at, parse_time
from agentctl.redknobs import knob_red_verify_slack
from agentctl.core import print_error, remote
from agentctl.percentile import pct
from agentctl.workflows import workflow_file_of
from agentctl.workflowcron import cron_next, scheduler_run_at, workflow_crons
from agentctl.forge import is_cancelled, stuck_durations
from agentctl.onmain import Landed, contains_local
from agentctl.redrecord import red_what
from agentctl.red import red_move
from agentctl.redoffer import red_offer


def red_verify_scheduled(store, it, f, sha, o_r, repo, t, *, runs):
    """A scheduled fix (red_verify_plan) at its deadline with no decided run containing it: a run of its workflow
    still undecided that will decide it holds it again, quietly; else the slot passed without verifying it --
    escalated (the scheduler never dispatched it, or its run ended without deciding it)."""
    d, wf = it["data"], it["data"].get("workflow")
    r = red_verify_run_on_way(o_r, repo, f, runs=runs)
    if r:
        line = (f"{red_what(d)}: fix {sha[:10]} awaits {wf} #{r.get('number')} ({r.get('status')}), the run that "
                f"decides it")
        red_move(store, it, "fix-pending", line, data={"fix": {**f, "verify_by": t + RED_VERIFY_HOLD}},
                 deadline_s=RED_VERIFY_HOLD, severity="info")
        return [line]
    since = [r for r in workflow_main_runs(o_r, f["verify_file"], runs)
             if r.get("createdAt") and parse_time(r["createdAt"]).timestamp() >= float(f.get("next_run_at") or 0) - 60
             ] if f.get("verify_file") else []
    why = (f"its {hhmmz(f['next_run_at'])} run #{since[-1].get('number')} ended {since[-1].get('conclusion')} "
           f"without deciding it" if since else f"no {wf} run was dispatched for its {hhmmz(f['next_run_at'])} slot")
    # A MISSED DEADLINE IS NEVER SILENT (the owner, 2026-11-21: Order independence #94 passed its `verified by 06:27Z`
    # with nobody at work): no run decided it by then -- back to a fixer (its live holder first), escalated
    return red_fix_unverifiable(store, it, f"fix {sha[:10]} unverified past its deadline "
                                           f"{hhmmz(f.get('verify_by') or it['deadline'])}: {why}", t)


def awaiting_nightly(slot: float, run_at: float) -> str:
    """The short form of awaiting_run, for the status line."""
    return f"awaiting {'the nightly' if run_at != slot else 'next scheduled'} run at {hhmmz(run_at)}"


def awaiting_run(slot: float, run_at: float) -> str:
    """What a scheduled fix waits for: the cron's run, or -- when the external scheduler dispatches it later -- that
    nightly, which the cron's own late run (cancelled as a duplicate) never is."""
    if run_at == slot:
        return f"awaiting next scheduled run at {hhmmz(slot)}"
    return (f"awaiting the nightly run at {hhmmz(run_at)} (the scheduler's repository_dispatch; GitHub's {hhmmz(slot)} cron "
            f"run is cancelled as a late duplicate): it proves the fix, no new red")


def red_verify_await(store, it, f, plan, t):
    """Into the quiet wait for a scheduled fix's run: its deadline is the plan's `by`, its level back to 0 (a landing
    is no escalation)."""
    d = it["data"]
    fix = {**f, "next_run_at": plan["slot"], "run_at": plan["run_at"], "verify_by": plan["by"], "verify_file": plan["file"]}
    line = (f"{red_what(d)}: fix {str(f.get('sha'))[:10]} {awaiting_run(plan['slot'], plan['run_at'])} "
            f"(verified by {hhmmz(plan['by'])})")
    red_move(store, it, "fix-pending", line, data={"fix": fix}, deadline_s=max(60.0, plan["by"] - t), severity="info",
             **({"level": 0} if it.get("level") else {}))
    return [line]


def red_fix_since(it):
    """When a fix-pending red's verification began: the tick that saw its queued fix land (a fix waits in the queue
    behind a red gate for hours, untested), else entering fix-pending."""
    f = it["data"].get("fix") or {}
    return max(float(it["entered_at"]), float(f.get("verify_since") or 0))


def red_fix_unverifiable(store, it, why, t):
    """A fix-pending that cannot rest any longer: offered again (escalated), its fix set aside so it does not snap back
    to fix-pending, the reason in its history -- the dispatcher gives it a fixer."""
    d = it["data"]
    f = d.get("fix") or {}
    h = {"at": iso_at(t), "holder": f.get("entry") or (f.get("sha") or "")[:10] or None, "outcome": f"UNVERIFIED: {why}"}
    upd = {"fix": None, "history": (d.get("history") or []) + [h]}
    if f.get("sha"):
        upd["unverified"] = (d.get("unverified") or []) + [f["sha"]]
    store.close_offer(f"red:{it['id']}", "unverified")
    red_offer(store, it, f"{red_what(d)}: {why}: offered again", escalate=True, data=upd)
    return [f"re-offered {red_what(d)} ({why[:80]})"]


RED_VERIFY_HOLD = 30 * 60       # s a run that will decide the fix, still undecided at the deadline, holds it again


RED_VERIFY_DURATION = 2 * 3600  # s a scheduled run is taken to last when none of its runs finished


VERIFY_RUNS_TTL = 5 * 60


def workflow_main_runs(o_r, wfile, runs):
    """The newest 30 runs on main of workflow file wfile (read at most every VERIFY_RUNS_TTL); [] when unread."""
    try:
        # listing: a fix is verified by a run CONTAINING it, the newest 30 read; none there keeps it pending, never refuted
        return runs.main_runs(o_r, wfile, 30, fresh_for=VERIFY_RUNS_TTL)
    except (Exception, SystemExit) as e:
        print_error(f"red verify: could not list {wfile} ({str(e)[:120]})")
        return runs.last_listed(o_r, wfile, 30) or []


def red_verify_plan(o_r, repo, workflow, after, *, runs):
    """{slot, by, file} for a fix of a red of `workflow` landed at `after`: the first scheduled slot after the landing,
    and when its run should have decided (slot + the p90 of its finished runs + RED_VERIFY_SLACK). None when the
    workflow has no schedule or its file cannot be read."""
    path, txt = workflow_file_of(repo, f"{remote()}/main", workflow) if repo and workflow else (None, "")
    slot = cron_next(workflow_crons(txt), after) if path else None
    if path is None or slot is None:
        return None
    live = [r for r in workflow_main_runs(o_r, os.path.basename(path), runs) if not is_cancelled(r)]
    duration = pct(stuck_durations(live), 0.9) or RED_VERIFY_DURATION
    run_at = scheduler_run_at(txt, slot)
    return {"slot": slot, "run_at": run_at, "by": run_at + duration + knob_red_verify_slack(),
            "file": os.path.basename(path)}


def red_verify_run_on_way(o_r, repo, f, *, runs):
    """The undecided run on main of a scheduled fix's workflow that will decide it -- created since its slot, or one
    containing the fix -- or None."""
    for r in workflow_main_runs(o_r, f["verify_file"], runs) if f.get("verify_file") else []:
        if r.get("status") != "completed" and (
                run_since_slot(r, f) or (repo and r.get("headSha") and contains_local(repo, f.get("sha"), r["headSha"]) is Landed.LANDED)):
            return r
    return None


def run_since_slot(r: Any, f: Any) -> Any:
    """The run was created since the scheduled fix's slot (a minute's grace)."""
    try:
        return parse_time(r.get("createdAt")).timestamp() >= float(f.get("next_run_at") or 0) - 60
    except (ValueError, TypeError, AttributeError):
        return False
