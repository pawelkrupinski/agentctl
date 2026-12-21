# agentctl, part `redtickopen`: the red tick's opening half: each observed red attached to its red or opened as one
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.landedtwin import functools
from agentctl.redretired import red_retired
from agentctl.redrecord import red_active_of, red_closed_of
from agentctl.red import red_settled_runs
from agentctl.redopen import red_attach_obs, red_open
from agentctl.redearly import early_attach, early_opened
from agentctl.redtickstage import tick_stage
from agentctl.ports import InboxSink, RunsReader, TimeSource


def tick_open_reds(store: Any, o_r: Any, repo: Any, t: Any, obs: Any, acts: Any, *, clock: TimeSource, retired: dict[Any, Any], runs: RunsReader, inbox: InboxSink) -> Any:
    """The store's active reds of the repo, each observed red attached to its red or opened as one (acts told)."""
    active = red_active_of(store, o_r)
    settled_of = functools.cache(lambda: red_settled_runs(store))
    for key, ob in (obs or {}).items():
        tick_stage(key, lambda: open_observed(store, o_r, repo, t, key, ob, active, settled_of, acts, clock=clock, retired=retired, runs=runs, inbox=inbox))
    return active


def run_already_judged(closed: Any, run: Any) -> bool:
    """A red's last spell ended cleared or verified past this run: an observation of it (or an older run) is STALE -- read from
    a snapshot older than the run that cleared the red (2026-12-21, afc0be1f2e12: cleared at 16:19:53, reopened at 16:19:54 by
    #11, the run its first spell had already ended on). Only a NEWER failing run is a recurrence."""
    if not closed or closed["state"] not in ("cleared", "verified"):
        return False
    return int((closed["data"].get("last_run") or {}).get("databaseId") or 0) >= int(run.get("databaseId") or 0)


def open_observed(store: Any, o_r: Any, repo: Any, t: Any, key: Any, ob: Any, active: Any, settled_of: Any, acts: Any, *, clock: TimeSource, retired: dict[Any, Any], runs: RunsReader, inbox: InboxSink) -> Any:
    it = active.get(key)
    if it:
        active[key] = red_attach_obs(store, early_attach(store, it, ob, repo, o_r, t, acts, run_jobs=runs.run_jobs), ob)
    elif (key, str(ob["run"].get("databaseId"))) not in settled_of() and not run_already_judged(red_closed_of(store, key), ob["run"]) \
            and not red_retired(o_r, {"red_kind": ob["red_kind"], "workflow": ob["workflow"],
                                      "last_run": ob["run"], "jobs": ob["jobs"]}, t,
                                      runs=runs, clock=clock, retired=retired):
        active[key] = early_opened(red_open(store, ob, repo, t, o_r, run_jobs=runs.run_jobs), acts, inbox=inbox)  # a retired check's run opens no red
