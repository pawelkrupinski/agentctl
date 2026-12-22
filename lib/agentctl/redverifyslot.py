# agentctl, part `redverifyslot`: a scheduled fix's verification: the wait for its run and the missed deadline
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import hhmmz, iso_at, parse_time
from agentctl.redrecord import red_what
from agentctl.red import red_move
from agentctl.ports import Item, RedStore, RunsReader
from agentctl.redoffer import red_offer
from agentctl.redverifyruns import red_verify_run_on_way, workflow_main_runs


def red_verify_scheduled(store: RedStore, it: Item, f: dict[str, Any], sha: str, o_r: str, repo: str | None, t: float, *,
                         runs: RunsReader) -> list[str]:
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


def red_verify_await(store: RedStore, it: Item, f: dict[str, Any], plan: dict[str, Any], t: float) -> list[str]:
    """Into the quiet wait for a scheduled fix's run: its deadline is the plan's `by`, its level back to 0 (a landing
    is no escalation)."""
    d = it["data"]
    fix = {**f, "next_run_at": plan["slot"], "run_at": plan["run_at"], "verify_by": plan["by"], "verify_file": plan["file"]}
    line = (f"{red_what(d)}: fix {str(f.get('sha'))[:10]} {awaiting_run(plan['slot'], plan['run_at'])} "
            f"(verified by {hhmmz(plan['by'])})")
    red_move(store, it, "fix-pending", line, data={"fix": fix}, deadline_s=max(60.0, plan["by"] - t), severity="info",
             **({"level": 0} if it.get("level") else {}))
    return [line]


def red_fix_since(it: Item) -> float:
    """When a fix-pending red's verification began: the tick that saw its queued fix land (a fix waits in the queue
    behind a red gate for hours, untested), else entering fix-pending."""
    f = it["data"].get("fix") or {}
    return max(float(it["entered_at"]), float(f.get("verify_since") or 0))


def red_fix_unverifiable(store: RedStore, it: Item, why: str, t: float) -> list[str]:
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


