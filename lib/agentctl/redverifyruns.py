# agentctl, part `redverifyruns`: the runs a scheduled fix is verified by: its workflow's runs on main, the plan of its next slot, the run on its way
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.timefmt import parse_time
from agentctl.redknobs import knob_red_verify_slack
from agentctl.core import print_error, remote
from agentctl.percentile import pct
from agentctl.workflows import workflow_file_of
from agentctl.workflowcron import cron_next, scheduler_run_at, workflow_crons
from agentctl.ports import Run, RunsReader
from agentctl.forge import is_cancelled, stuck_durations
from agentctl.onmain import Landed, contains_local


RED_VERIFY_DURATION = 2 * 3600  # s a scheduled run is taken to last when none of its runs finished


VERIFY_RUNS_TTL = 5 * 60


def workflow_main_runs(o_r: str, wfile: str, runs: RunsReader) -> list[Run]:
    """The newest 30 runs on main of workflow file wfile (read at most every VERIFY_RUNS_TTL); [] when unread."""
    try:
        # listing: a fix is verified by a run CONTAINING it, the newest 30 read; none there keeps it pending, never refuted
        return runs.main_runs(o_r, wfile, 30, fresh_for=VERIFY_RUNS_TTL)
    except (Exception, SystemExit) as e:
        print_error(f"red verify: could not list {wfile} ({str(e)[:120]})")
        return runs.last_listed(o_r, wfile, 30) or []


def red_verify_plan(o_r: str, repo: str | None, workflow: str | None, after: float, *,
                    runs: RunsReader) -> dict[str, Any] | None:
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


def red_verify_run_on_way(o_r: str, repo: str | None, f: dict[str, Any], *, runs: RunsReader) -> Run | None:
    """The undecided run on main of a scheduled fix's workflow that will decide it -- created since its slot, or one
    containing the fix -- or None."""
    for r in workflow_main_runs(o_r, f["verify_file"], runs) if f.get("verify_file") else []:
        if r.get("status") != "completed" and (
                run_since_slot(r, f) or (repo and r.get("headSha") and contains_local(repo, f.get("sha", ""), r["headSha"]) is Landed.LANDED)):
            return r
    return None


def run_since_slot(r: Run, f: dict[str, Any]) -> bool:
    """The run was created since the scheduled fix's slot (a minute's grace)."""
    try:
        return parse_time(r.get("createdAt", "")).timestamp() >= float(f.get("next_run_at") or 0) - 60
    except (ValueError, TypeError, AttributeError):
        return False
