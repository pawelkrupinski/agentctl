# agentctl, part `redculprit`: a red's culprit and author: its culprit search from the runs' verdict, and the live author of its newest commit
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.core import print_error
from agentctl.repos import RED_PRIMARY
from agentctl.ports import Job, Observation, RedStore
from agentctl.redauthors import red_authors
from agentctl.blameopen import blame_open, culprit_of, drift_judged_runs


def red_culprit_search(store: RedStore, ob: Observation, repo: str | None, t: float, o_r: str | None, *,
                       run_jobs: Callable[[str, Any], list[Job]] | None = None) -> dict[str, Any]:
    """{culprit, blame} of a red opened from observation ob: THE CULPRIT (blame.py) searched from a completed run's
    verdict -- a gate test red only. An EARLY red (redearly.py: its run still in progress) gets none: it carries its
    `early`, and early_settle opens the search when its run completes failing. A drift red's range is read over the
    runs that ran its row (drift_judged_runs: run_jobs reads a run's jobs)."""
    if ob.get("early"):
        return {"early": ob["early"], "culprit": None, "blame": None}
    try:
        ob = dict(ob, runs_list=drift_judged_runs(o_r or RED_PRIMARY, ob, run_jobs))
    except (Exception, SystemExit) as e:  # an unread job list: the red's own runs, as before the debounce
        print_error(f"red open: drift boundaries unread ({str(e)[:160]})")
    out: dict[str, Any] = {}
    try:
        if ob["kind"] == "test" and ob["red_kind"] in ("gate", "outside"):
            out["culprit"] = culprit_of(repo, {"runs": ob["runs_list"]})
    except (Exception, SystemExit) as e:
        print_error(f"red open: no culprit named ({str(e)[:160]})")
    try:
        out["blame"] = blame_open(store, repo, o_r or RED_PRIMARY, ob, t)
    except (Exception, SystemExit) as e:
        out["blame"] = {"state": "none", "why": f"its range could not be read ({str(e)[:120]})"}
    return out


def red_author(repo: str | None, store: RedStore, ob: Observation, t: float) -> dict[str, Any] | None:
    """The live author of the red run's newest commit, from the change that landed it (its recorded session and
    worktree; audit #15: never an inherited environment), live = an agent process in that worktree, active lately."""
    u = {"run": ob["run"], "runs": ob["runs_list"]}
    for a in red_authors(repo, store, u, t):
        if a["live"] and a.get("session"):  # a change item's recorded author, never a worktree that merely holds the commit
            return {"worktree": a["worktree"], "session": a.get("session"), "shas": a["shas"][:5]}
    return None
