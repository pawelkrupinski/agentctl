# agentctl, part `reduntracked`: a check never green is not tracked: the never-green record and untracking.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
from typing import Any, Collection, Sequence
from agentctl.answer import Answer
from agentctl.statemachines import is_terminal
from agentctl.redknobs import knob_ever_green_recheck
from agentctl.core import attempt, print_error
from agentctl.gating import main_workflow_files
from agentctl.redrepos import red_is_other
from agentctl.ports import Item, Job, MetaOffers, Observation, Run, RunsReader, MetaRows, TimeSource
from agentctl.ciwhy import decided_runs, registry_name
from agentctl.redrecord import canon_job, red_obs_for
from agentctl.red import red_move, red_stop_holder
from agentctl.redunits import red_obs_of_units


# A CHECK THAT HAS NEVER BEEN GREEN IS NOT TRACKED (the owner, 2026-11-19, of "Alert backtest #9 -> IN PROGRESS ... fix
# 4528ed2 awaiting next scheduled run at 12:41Z": "remove it from tracked reds and don't alert in status line until it
# gets green for the first time, remember that for the future"). Alert backtest was born red on 2026-11-18 and failed
# its first nine runs: every one of them a red with offers, fixers, refuted fixes and a status-line mention, for a check
# that had never once passed. Now a red of a workflow that has NEVER had a green run on main -- or, in a workflow that
# has, of a job that never concluded success in a run on main -- is UNTRACKED: no item opens (so no offer, fixer, owner
# ask, inbox line, status-line mention or watchdog invariant), an open one is closed quietly, and ci-why and the status
# line leave it out; `agentctl red status -v` lists it under "untracked (never green)", for information. The first green
# run makes its next red an ordinary one. "Ever green" is GitHub's run history on main: a green run among the snapshot's
# runs, else `run list --status success`; a job, its success in any run of the snapshot's list, else in the workflow's
# green runs further back (EVER_GREEN_LOOKBACK_*, below).
# A green once seen is kept in the store (meta EVER_GREEN_META) for good; a never-green answer is asked again after
# EVER_GREEN_RECHECK. Anything unread keeps the red tracked: the rule never hides a red on an unknown. It applies to the
# reds of runs on main (gate, outside, stuck, a branch's prediction); main's local checks and flakes are tracked as ever.
EVER_GREEN_META = "ever_green"        # store meta: {repo: {"flows": {workflow: run id}, "jobs": {workflow: {job: run id}}}}
UNTRACKED_META = "red_untracked"      # store meta: {repo: [{key, workflow, jobs, run, why}]}: red status -v's list
EVER_GREEN_JOB_RUNS = 10              # runs of the snapshot's list read for a job's success, at most
# A JOB IS GREEN IF ANY GREEN RUN ON MAIN SHOWS IT SUCCEEDED (the owner, 2026-11-29: Alert backtest, green in runs
# 46002776015 and 46153362921, was listed "untracked (never green)": the newest green run was a workflow_dispatch that
# SKIPPED the `report (scheduled run)` job, and the snapshot's window held no other green run, so that job looked never
# passed). A skipped job is no evidence either way, so when the snapshot's runs do not show the job green the look goes
# back through the workflow's green runs on main (one listing of EVER_GREEN_LOOKBACK_LISTED, kept for the recheck
# interval and shared by the workflow's jobs) and reads the jobs of at most EVER_GREEN_LOOKBACK_READS of them beyond the
# window's. The bound keeps `ci-why` / `red status` fast: a run's jobs are one gh call each (kept once decided), a
# never-green answer is asked again only after EVER_GREEN_RECHECK, and a job found green is kept in the store for good.
# A history longer than the bound without the job is "never green": by then it has not passed in 25 green runs.
EVER_GREEN_LOOKBACK_LISTED = 50       # green runs of the workflow listed for the look back, at most
EVER_GREEN_LOOKBACK_READS = 25        # of them, runs whose jobs are read (those of the window aside), at most
UNTRACKED_KINDS = ("gate", "outside", "stuck-run", "predicts")
_UNREAD: dict[str, Any] = {}  # newest_green_main raised: the answer is unknown, not 'never green'


def ever_green_record(store: MetaRows) -> dict[str, Any]:
    try:
        v = json.loads(store.meta_get(EVER_GREEN_META) or "{}")
        return v if isinstance(v, dict) else {}
    except (ValueError, TypeError):
        return {}


def ever_green_note(store: MetaOffers, o_r: str, workflow: str, run_id: int | None, jobs: Collection[str] = ()) -> None:
    """Records workflow (and its green jobs) as green once, in the store; only a change is written."""
    rec = ever_green_record(store)
    mine = rec.setdefault(o_r, {})
    flows, js = mine.setdefault("flows", {}), mine.setdefault("jobs", {}).setdefault(workflow, {})
    fresh = [j for j in jobs if j not in js]
    if workflow in flows and not fresh:
        return
    flows.setdefault(workflow, run_id)
    for j in fresh:
        js[j] = run_id
    store.meta_set(EVER_GREEN_META, json.dumps(rec, sort_keys=True))


def green_job_names(jobs: list[Job] | None):
    names: list[str] = [j["name"] for j in jobs or [] if j.get("conclusion") == "success" and j.get("name")]
    return sorted({canon_job(name) for name in names})


def job_matches(name: str, job: str):
    a, b = canon_job(name), canon_job(job)
    return a == b or registry_name(a) == registry_name(b) and " / " not in b


def decided_run_jobs(o_r: str, rid: int | None, *, runs: RunsReader):
    return runs.run_jobs(o_r, rid)


def _main_wfile(o_r: str, workflow: str) -> str:
    """The file main names workflow by (the name itself when it names none)."""
    return main_workflow_files(o_r).get(workflow, workflow) if not red_is_other(o_r) else workflow


def newest_green_main(o_r: str, workflow: str, *, runs: RunsReader):
    """The newest green run of workflow on main from GitHub (its file when main names it), or None."""
    wfile = _main_wfile(o_r, workflow)
    # listing: GitHub's own success filter; [] is 'never green' only from this complete filtered answer
    return first_green(runs.main_runs(o_r, wfile, 1, status="success"))


def first_green(listed: Sequence[Run] | None) -> Run | None:
    """The first run of a success-filtered listing that concluded success, None for none (or no listing)."""
    return next((r for r in listed or [] if r.get("conclusion") == "success"), None)


def _completed_green(runs: Any) -> Any:
    """The first completed run of runs that concluded success, or None."""
    return next((r for r in runs or [] if r.get("status") == "completed" and r.get("conclusion") == "success"), None)


def workflow_ever_green(store: MetaOffers, o_r: str, workflow: str, runs: list[Run], now_: float, *, ci_runs: RunsReader, clock: TimeSource, never_green_at: dict[tuple[str, ...], float]):
    """YES when workflow has had a green run on main, NO when GitHub says it never had, UNKNOWN when unread."""
    t = now_
    if workflow in (ever_green_record(store).get(o_r) or {}).get("flows", {}):
        return Answer.YES
    green = _completed_green(runs)
    if not green:
        if _never_green_recently(never_green_at, (o_r, workflow), t):
            return Answer.NO
        # SystemExit: NoToken
        green = attempt(lambda: newest_green_main(o_r, workflow, runs=ci_runs), _UNREAD, catch=(Exception, SystemExit))
        if green is _UNREAD:
            return Answer.UNKNOWN
    if not green:
        never_green_at[(o_r, workflow)] = t
        return Answer.NO
    ever_green_note(store, o_r, workflow, green.get("databaseId"))
    return Answer.YES


def _never_green_recently(never_green_at: dict[Any, Any], key: tuple[str, ...], t: float) -> bool:
    """True when the workflow (or job) of `key` was found never green within EVER_GREEN_RECHECK before t."""
    at = never_green_at.get(key)
    return at is not None and t - at < knob_ever_green_recheck()


def _has_success(runs: list[Any]) -> bool:
    return any(r.get("conclusion") == "success" for r in runs)


def _job_candidate_runs(o_r: Any, workflow: Any, runs: Any, *, ci_runs: RunsReader) -> list[Any]:
    """The runs whose jobs are read for a job's green: the decided ones, green first (EVER_GREEN_JOB_RUNS of them), led
    by the newest green run on main when none of them is green."""
    cands = sorted(decided_runs(runs), key=lambda r: r.get("conclusion") != "success")[:EVER_GREEN_JOB_RUNS]
    if not _has_success(cands):
        g = attempt(lambda: newest_green_main(o_r, workflow, runs=ci_runs), None, catch=(Exception, SystemExit))
        cands = ([g] if g else []) + cands
    return cands


def _job_green_in_runs(store: Any, o_r: Any, workflow: Any, job: Any, cands: list[Any], *, ci_runs: RunsReader) -> Answer:
    """YES when a run of cands has job green (every green job found is noted), UNKNOWN when a green run could not be read
    (its jobs may hold this one), NO when none of them has it."""
    for r in cands:
        rid = r.get("databaseId")
        try:
            jobs = decided_run_jobs(o_r, rid, runs=ci_runs)
        except (Exception, SystemExit):
            if r.get("conclusion") == "success":
                return Answer.UNKNOWN
            continue
        greens = green_job_names(jobs)
        if greens:
            ever_green_note(store, o_r, workflow, rid, greens)
        if any(job_matches(g, job) for g in greens):
            return Answer.YES
    return Answer.NO


def _job_green_in_history(store: Any, o_r: Any, workflow: Any, job: Any, read: list[Any], *, ci_runs: RunsReader) -> Answer:
    """The look back: YES when a green run of workflow on main beyond `read` (the runs already read) has job green,
    UNKNOWN when the listing or a green run's jobs could not be read, NO when none of the bounded history has it."""
    try:
        listed = ci_runs.main_runs(o_r, _main_wfile(o_r, workflow), EVER_GREEN_LOOKBACK_LISTED, status="success",
                                   fresh_for=knob_ever_green_recheck())
    except (Exception, SystemExit):
        return Answer.UNKNOWN
    older = unread_green_runs(listed, read)
    return _job_green_in_runs(store, o_r, workflow, job, older[:EVER_GREEN_LOOKBACK_READS], ci_runs=ci_runs)


def unread_green_runs(listed: list[Any], read: list[Any]) -> list[Any]:
    """The successful runs of `listed` that are not among the runs already `read`."""
    done = {r.get("databaseId") for r in read}
    return [r for r in listed if r.get("conclusion") == "success" and r.get("databaseId") not in done]


def _job_green_in_window_or_history(store: Any, o_r: Any, workflow: Any, job: Any, cands: list[Any], *, ci_runs: RunsReader) -> Answer:
    """_job_green_in_runs over the window's candidates, then, when they hold no green of the job, over the look back."""
    seen = _job_green_in_runs(store, o_r, workflow, job, cands, ci_runs=ci_runs)
    return _job_green_in_history(store, o_r, workflow, job, cands, ci_runs=ci_runs) if seen is Answer.NO else seen


def job_ever_green(store: MetaOffers, o_r: str, workflow: str, job: str, runs: list[Run], now_: float, *, ci_runs: RunsReader, clock: TimeSource, never_green_at: dict[tuple[str, ...], float]):
    """YES when job of (ever green) workflow concluded success in a run on main; NO when it did in none of the runs
    read -- the snapshot's window, then the bounded look back through the workflow's green runs (a skipped job there is
    no evidence) --, every green one read; UNKNOWN (tracked) otherwise."""
    t = now_
    known = ((ever_green_record(store).get(o_r) or {}).get("jobs") or {}).get(workflow) or {}
    if any(job_matches(k, job) for k in known):
        return Answer.YES
    if _never_green_recently(never_green_at, (o_r, workflow, job), t):
        return Answer.NO
    cands = _job_candidate_runs(o_r, workflow, runs, ci_runs=ci_runs)
    if not _has_success(cands):
        return Answer.UNKNOWN  # no green run to read its jobs from: unknown, tracked
    seen = _job_green_in_window_or_history(store, o_r, workflow, job, cands, ci_runs=ci_runs)
    if seen is Answer.NO:
        never_green_at[(o_r, workflow, job)] = t
    return seen


def _never_green_jobs(store: Any, o_r: Any, ob: Any, wf: Any, runs: Any, now_: Any, *, ci_runs: RunsReader, clock: Any, never_green_at: dict[Any, Any]) -> Any:
    """Why a gate or outside red is untracked when every one of its jobs never passed on main, or None."""
    jobs = [j for j in ob.get("jobs") or [ob.get("job")] if j and j not in ("?", "infra", "stuck")]
    if jobs and all(job_ever_green(store, o_r, wf, j, runs, now_, ci_runs=ci_runs, clock=clock, never_green_at=never_green_at) is Answer.NO for j in jobs):
        return f"never green: {', '.join(jobs)} of {wf} never passed on main"
    return None


def red_never_green(store: MetaOffers, o_r: str, ob: Observation, now_: float, *, ci_runs: RunsReader, clock: TimeSource, never_green_at: dict[tuple[str, ...], float]):
    """Why observation ob is untracked ("never green: ..."), or None (tracked). Its workflow never green on main; or, a
    gate or outside red, every one of its jobs never green there."""
    if ob.get("red_kind") not in UNTRACKED_KINDS or not ob.get("workflow"):
        return None
    wf, runs = ob["workflow"], ob.get("runs_list") or []
    g = workflow_ever_green(store, o_r, wf, runs, now_, ci_runs=ci_runs, clock=clock, never_green_at=never_green_at)
    if g is Answer.NO:
        return f"never green: {wf} has had no green run on main"
    if g is Answer.UNKNOWN or ob.get("red_kind") not in ("gate", "outside"):
        return None
    return _never_green_jobs(store, o_r, ob, wf, runs, now_, ci_runs=ci_runs, clock=clock, never_green_at=never_green_at)


def red_split_untracked(store: MetaOffers, o_r: str, obs: dict[str, Observation], now_: float, *, ci_runs: RunsReader, clock: TimeSource, never_green_at: dict[tuple[str, ...], float]) -> tuple[dict[str, Observation], dict[str, tuple[Observation, str]]]:
    """(tracked obs, {key: (ob, why)} untracked): the observations of checks never green on main set apart."""
    whys = {key: _never_green_or_tracked(store, o_r, key, ob, now_, ci_runs=ci_runs, clock=clock, never_green_at=never_green_at)
            for key, ob in (obs or {}).items()}
    return split_by_why(obs or {}, whys)


def split_by_why(obs: dict[str, Observation], whys: dict[str, str | None]) -> tuple[dict[str, Observation], dict[str, tuple[Observation, str]]]:
    """(tracked obs, {key: (ob, why)} untracked): the observations with no `why` are tracked, the others untracked."""
    tracked = {key: ob for key, ob in obs.items() if not whys[key]}
    untracked = {key: (ob, why) for key, ob in obs.items() if (why := whys[key])}
    return tracked, untracked


def _never_green_or_tracked(store: MetaOffers, o_r: str, key: str, ob: Observation, now_: float, *, ci_runs: RunsReader, clock: TimeSource, never_green_at: dict[tuple[str, ...], float]) -> str | None:
    """Why observation ob (named key) is untracked; None when tracked, a check that cannot be told counting as tracked (said)."""
    try:
        why: str | None = red_never_green(store, o_r, ob, now_, ci_runs=ci_runs, clock=clock, never_green_at=never_green_at)
    except (Exception, SystemExit) as e:
        print_error(f"red: could not tell whether {key} was ever green ({str(e)[:120]}): tracked")
        return None
    return why


def red_note_untracked(store: MetaOffers, o_r: str, untracked: dict[str, tuple[Observation, str]]):
    """The untracked reds of o_r kept in the store (meta UNTRACKED_META) for red status -v; written only on a change."""
    try:
        cur = json.loads(store.meta_get(UNTRACKED_META) or "{}")
        cur = cur if isinstance(cur, dict) else {}
    except (ValueError, TypeError):
        cur = {}
    rows = [{"key": k, "workflow": ob["workflow"], "jobs": ob.get("jobs") or [], "why": why,
             "run": {x: (ob.get("run") or {}).get(x) for x in ("number", "databaseId")}}
            for k, (ob, why) in sorted(untracked.items())]
    if cur.get(o_r, []) == rows:
        return
    if rows:
        cur[o_r] = rows
    else:
        cur.pop(o_r, None)
    store.meta_set(UNTRACKED_META, json.dumps(cur, sort_keys=True))


def red_untracked_list(store: MetaRows) -> list[tuple[str, dict[str, Any]]]:
    """[(repo, row)] of every untracked red (red_note_untracked's)."""
    try:
        cur = json.loads(store.meta_get(UNTRACKED_META) or "{}")
    except (ValueError, TypeError):
        return []
    return [(o_r, r) for o_r, rows in sorted((cur or {}).items()) for r in rows or []]


def red_untracked_runs(store: MetaOffers, o_r: str, units: list[Any], *, ci_runs: RunsReader, clock: TimeSource, never_green_at: dict[tuple[str, ...], float]) -> dict[tuple[str, int | None], str]:
    """{(workflow, run id): why} of the runs whose every red is untracked (ci-why and the status line leave them out)."""
    obs = red_obs_for(o_r, red_obs_of_units(units))
    _tracked, untracked = red_split_untracked(store, o_r, obs, clock.time(), ci_runs=ci_runs, clock=clock, never_green_at=never_green_at)
    return runs_all_untracked(obs, untracked)


def runs_all_untracked(obs: dict[str, Observation], untracked: dict[str, tuple[Observation, str]]) -> dict[tuple[str, int | None], str]:
    """{(workflow, run id): the why of its first red} of the runs whose every observation is untracked."""
    runs: dict[tuple[str, int | None], list[str | None]] = {}
    for ob in obs.values():
        k = (ob["workflow"], ob["run"].get("databaseId"))
        runs.setdefault(k, []).append(untracked.get(ob["key"], (None, None))[1])
    return {k: str(whys[0]) for k, whys in runs.items() if all(whys)}


def red_active_untracked(store: MetaOffers, o_r: str, it: Item, untracked: dict[str, tuple[Observation, str]], obs: dict[str, Observation] | None, now_: float, *, ci_runs: RunsReader, clock: TimeSource, never_green_at: dict[tuple[str, ...], float]):
    """Why an open red is untracked now (its observation is, or its workflow/jobs were never green on main), else None.
    Only on a read observation (obs not None): an unknown never closes a red."""
    if obs is None or is_terminal("red", it["state"]):
        return None
    d = it["data"]
    if d["key"] in untracked:
        return untracked[d["key"]][1]
    if d["key"] in obs:
        return None
    wf = d.get("workflow")
    ob = {"red_kind": d.get("red_kind"), "workflow": wf, "jobs": d.get("jobs") or [d.get("job")],
          "runs_list": ci_runs.main_runs_of(o_r).runs_of(wf)}
    try:
        return red_never_green(store, o_r, ob, now_, ci_runs=ci_runs, clock=clock, never_green_at=never_green_at)
    except (Exception, SystemExit):
        return None


def red_untrack(store: MetaOffers, it: Item, why: str):
    """An open red of a check never green on main, closed quietly: its offer closed, its holder told to stop, no inbox
    line (the owner: no alert until it is green once)."""
    store.close_offer(f"red:{it['id']}", "cleared")
    red_stop_holder(store, it["data"]["key"], f"untracked: {why}", "red cleared")
    return red_move(store, it, "cleared", f"untracked: {why}", severity="info")
