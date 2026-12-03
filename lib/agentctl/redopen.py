# agentctl, part `redopen`: opening a red and what it reads: opening, attaching, its author and the culprit search
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import StaleVersion
from agentctl.core import SHORT, attempt, print_error
from agentctl.repos import RED_PRIMARY
from agentctl.redrepos import red_gate_flows, red_identity, red_is_other
from agentctl.runsigs import classifier_version, run_sigs
from agentctl.redrecord import red_active, red_obs_for
from agentctl.blameopen import blame_open, culprit_of, drift_judged_runs
from agentctl.redunits import red_obs_of_units, red_units, sigs_no_verdict
from agentctl.redauthors import red_authors
from agentctl.runresolve import resolve_run


def red_open(store, ob, repo, t, o_r=None, *, run_jobs: Any = None):
    """A new red item (state red) from its first observation; its author recorded from the change that landed it. o_r:
    its repo (red_repo_key already in ob's key); the primary's reds carry none. run_jobs(o_r, run id): a run's jobs, for a
    drift red's boundaries (drift_judged_runs); None reads none."""
    key = ob["key"]
    iid, n = key, 1
    while store.item("red", iid) is not None:  # an earlier spell of the same red is terminal: a new item
        n += 1
        iid = f"{key}.{n}"
    data = {"key": key, "workflow": ob["workflow"], "jobs": ob["jobs"], "job": ob["job"], "kind": ob["kind"],
            "line": ob["line"], "red_kind": ob["red_kind"], "gate": ob["gate"], "predicts": ob.get("predicts"),
            "runs": sorted(ob["names"]), "last_run": ob["run"], "opened_run": ob["run"], "opened_at": t, "attempts": 0, "history": [],
            "classifier": classifier_version()}
    if o_r and red_is_other(o_r):
        data["repo"] = o_r
    data.update(red_identity(data))
    if ob["kind"] == "test" and ob["red_kind"] in ("gate", "outside"):
        try:
            data["author"] = red_author(repo, store, ob, t)
        except (Exception, SystemExit) as e:
            print_error(f"red: no author for {key} ({str(e)[:120]})")
    data.update(red_culprit_search(store, ob, repo, t, o_r, run_jobs=run_jobs))
    return store.put_item("red", iid, "red", data)


def red_culprit_search(store, ob, repo, t, o_r, *, run_jobs: Any = None):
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
    out = {}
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


def _attach_update(d: dict[str, Any], ob: dict[str, Any], newer: bool, cv: str) -> dict[str, Any]:
    """The fields a newer run failing the same way sets (THE JOBS FAILING NOW, issue 20261104T040527-1b4212:
    convergence #834's prompt named the German leg, which failed in #818 and passed in #834): a newer run's failing jobs
    replace the red's; every job it was ever seen failing stays in jobs_seen, which the re-keyed merge matches on."""
    runs = sorted(set(d.get("runs") or []) | set(ob["names"]))
    seen = sorted(set(d.get("jobs_seen") or d.get("jobs") or []) | set(ob["jobs"]))
    upd = {"runs": runs, "jobs": sorted(ob["jobs"]) if newer else sorted(set(d.get("jobs") or []) | set(ob["jobs"])),
           "jobs_seen": seen, "classifier": cv}  # observed under this classifier's key
    if newer:
        upd["last_run"] = ob["run"]
    return upd


def _attach_stored(store: Any, it: Any, upd: dict[str, Any]) -> Any:
    """upd stored on the red; a ticking writer moved it (StaleVersion): re-read and re-apply, never lose the attach --
    an unattached newer run reads as "no longer this failure" to a block's probe and discards its question."""
    for attempt in range(5):
        try:
            store.update_item("red", it["id"], it["version"], upd)
            break
        except StaleVersion:
            if attempt == 4:
                raise
            it = store.item("red", it["id"])
    return store.item("red", it["id"])


def red_attach_obs(store, it, ob):
    """A newer run failing the same way: attached to the red (its runs, its newest run)."""
    d = it["data"]
    runs = sorted(set(d.get("runs") or []) | set(ob["names"]))
    newer = int(ob["run"].get("databaseId") or 0) > int((d.get("last_run") or {}).get("databaseId") or 0)
    cv = classifier_version()
    if runs == d.get("runs") and not newer and sorted(ob["jobs"]) == sorted(d.get("jobs") or []) \
            and d.get("classifier") == cv:
        return it
    return _attach_stored(store, it, _attach_update(d, ob, newer, cv))


def stamp_author(store: Any, it: Any, author: Any, run: Any) -> Any:
    """The red item `it`, its author recorded from the run's head when it is a red one without any."""
    if not (author and it["state"] == "red" and not it["data"].get("author")):
        return it
    store.update_item("red", it["id"], it["version"], {"author": dict(author, shas=[run.get("headSha")])})
    return store.item("red", it["id"])


def red_attach(store, workflow, run, author=None, o_r=None, *, runs):
    """WATCH RED (the landed watch): the run's failures opened or attached, its author offered first. run: the run (a
    dict), or its number."""
    o_r = o_r or SHORT["movies"]
    if not isinstance(run, dict):
        _name, run = resolve_run(o_r, run, runs=runs)
        if run is None:
            return []
    sigs: list[Any] = attempt(lambda: run_sigs(o_r, run, workflow), [], catch=(Exception, SystemExit))
    if sigs_no_verdict(sigs):
        return []  # an incomplete run: no verdict, no red to open
    gate = workflow in {g for g, _ in red_gate_flows(o_r)}
    obs = red_obs_for(o_r, red_obs_of_units(red_units(o_r, workflow, run, [run], sigs, gate)))
    active, out = red_active(store), []
    for key, ob in obs.items():
        it = active.get(key) or red_open(store, ob, None, store.clock(), o_r)
        it = red_attach_obs(store, it, ob)
        out.append(stamp_author(store, it, author, run))
    return out


def red_author(repo, store, ob, t):
    """The live author of the red run's newest commit, from the change that landed it (its recorded session and
    worktree; audit #15: never an inherited environment), live = an agent process in that worktree, active lately."""
    u = {"run": ob["run"], "runs": ob["runs_list"]}
    for a in red_authors(repo, store, u, t):
        if a["live"] and a.get("session"):  # a change item's recorded author, never a worktree that merely holds the commit
            return {"worktree": a["worktree"], "session": a.get("session"), "shas": a["shas"][:5]}
    return None


