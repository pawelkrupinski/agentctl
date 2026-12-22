# agentctl, part `checkpoll`: the remote check's poll of the forge: the run found, its jobs and progress, a ghost run, the verdict by jobs or by conclusion (remote_poll, remote_check_polled)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Collection, Mapping, Sequence
from agentctl.storeknobs import knob_remote_ghost
from agentctl.core import print_error
from agentctl.classify import GHOST_RUN_MARK
from agentctl.procs import Terminated
from agentctl.forgeapi import api
from agentctl.forge import forge_actions_run, forge_actions_runs, forge_find_run, forge_status_index_caught_up, runs_at_tip, workflow_runs_of
from agentctl.joblog import fetch_failed_log, job_log_lines, relevant_lines, runner_lost_notes
from agentctl.checkrunjobs import JOB_FAILED, REMOTE_WORKFLOW, jobs_verdict, remote_progress, remote_read_bounds, verdict_jobs
from agentctl.checksummary import save_remote
from agentctl.dispatchrecords import save_dispatch


REMOTE_LISTED_PAGES = 5  # pages of 100 of each status read before a ghost check says it cannot tell


def _status_lists(o_r: Any, status: Any, rid: Any) -> Any:
    """True: GitHub's listing of runs in this status names rid; False: it does not (paged to its end); None: more pages
    than REMOTE_LISTED_PAGES, so absent from what was read proves nothing (never a ghost)."""
    for page in range(1, REMOTE_LISTED_PAGES + 1):
        runs = workflow_runs_of(api(o_r, "GET", "actions/runs", {"status": status, "per_page": 100, "page": page}))
        if names_run(runs, rid):
            return True
        if len(runs) < 100:
            return False
    return None


# the statuses GitHub lists an undecided run under: a run waiting for a runner it has not assigned is `pending`, absent
# from queued and in_progress (issue 4ddc4a, run 46134750959: cancelled as a ghost; movies 607ea91996 reads them too)
LISTED_UNDECIDED = ("queued", "in_progress", "pending", "waiting", "requested")


def _newest_page_open(o_r: Any, rid: Any) -> bool:
    """GitHub's unfiltered newest page names run rid, not completed. That page is current while the status-filtered
    index lags (2026-12-02: over an hour, the completed and queued listings each on their own lag); the runner scheduler
    reads it too (movies ded52bacc4)."""
    # listing: the newest 100 only; a run absent from it falls to the status listings above, never a ghost by itself
    return names_open_run(workflow_runs_of(api(o_r, "GET", "actions/runs", {"per_page": 100})), rid)


def names_run(runs: Sequence[dict[str, Any]], rid: object) -> bool:
    """Some run of the page is run rid."""
    return any(str(r.get("id")) == str(rid) for r in runs)


def names_open_run(runs: Sequence[dict[str, Any]], rid: object) -> bool:
    """Some run of the page is run rid and not completed."""
    return any(str(r.get("id")) == str(rid) and r.get("status") != "completed" for r in runs)


def remote_run_listed(o_r: str, rid: object) -> bool:
    """GitHub's listings of undecided runs name run rid (what the runner scheduler reads: the status listings and the
    unfiltered newest page); True when they cannot be read (unsure: never a ghost)."""
    try:
        return _newest_page_open(o_r, rid) or any(_status_lists(o_r, status, rid) is not False
                                                   for status in LISTED_UNDECIDED)
    except (Exception, SystemExit):
        return True


def _check_job_started(jobs: Any) -> Any:
    """Some job but the plan's has left the queue (and was not skipped)."""
    return any(j.get("name") != "plan" and j.get("status") != "queued" and j.get("conclusion") != "skipped"
               for j in jobs or [])


def remote_ghost(o_r: str, rem: dict[str, Any], jobs: Any, t: float, created_at: Any = None) -> dict[str, Any]:
    """rem with `unlisted_at` kept while its run waits with no check job started and GitHub's listings leave it out (a
    GHOST, above); status `abandoned` (+ `ghost`) past REMOTE_GHOST of that, once GitHub's index has caught up past the
    run's creation `created_at` (forge_status_index_caught_up: a lagging index omits every new run, and a re-check's run too)."""
    if _check_job_started(jobs) or not jobs or remote_run_listed(o_r, rem["run"]):
        return {k: v for k, v in rem.items() if k != "unlisted_at"}
    rem = {**rem, "unlisted_at": rem.get("unlisted_at") or t}
    if t - float(rem["unlisted_at"]) >= knob_remote_ghost() and forge_status_index_caught_up(o_r, created_at):
        rem.update(status="abandoned", ghost=True, decided_at=t,
                   out=f"{REMOTE_WORKFLOW} run {rem['run']} queued {int((t - float(rem['unlisted_at'])) // 60)} min with "
                       f"no check job started, and GitHub's undecided-run listing omits it ({GHOST_RUN_MARK}): "
                       "cancelled, checked again")
    return rem


def remote_jobs_summary(jobs: Any) -> list[dict[str, Any]]:
    """The run's jobs as `land status <id>` prints them: name, status, conclusion, started."""
    return [{"name": j.get("name"), "status": j.get("status"), "conclusion": j.get("conclusion"),
             "created_at": j.get("created_at"), "started_at": j.get("started_at"),
             "completed_at": j.get("completed_at")} for j in jobs or []]


def remote_poll(o_r: str, rem: dict[str, Any], now: float) -> dict[str, Any]:
    """STATELESS: the remote check's state from the forge alone -- the run (found by its check/ branch and tip when its id
    is not known yet), its status, and for a decided run the verdict: decided by its verdict jobs while it still runs
    (VERDICT_JOBS above), else by its conclusion. Returns the updated record (a copy), its stamps at `now`; raises when the
    forge cannot be read."""
    rem = dict(rem)
    if rem.get("run") is None:
        hit = remote_run_found(o_r, rem)
        if not hit:
            return rem
        rem["run"] = hit["id"]
    run = forge_actions_run(o_r, rem["run"])
    status = run.get("status")
    rem["run_status"] = status
    rem, jobs = remote_progressed(o_r, rem, status, run, now)
    name = f"{REMOTE_WORKFLOW} run {rem['run']} (#{run.get('run_number')})"
    if rem.get("status"):
        return rem
    if status == "waiting":  # queued: a ghost no runner will ever take (above)?
        rem = remote_ghost(o_r, rem, jobs, now, run.get("created_at"))
        if rem.get("status"):
            return rem
    if status in ("running", "waiting"):
        return remote_decided_by_jobs(o_r, rem, run, name, jobs, now)
    if status in ("success", "failure", "cancelled", "skipped"):
        jobs = remote_run_jobs(o_r, rem["run"])
        remote_decided_by_run(o_r, rem, run, name, status, now, jobs)
        rem["jobs"] = remote_jobs_summary(jobs)  # the rows' ends (checkrows.py)
    return rem


def remote_run_jobs(o_r: str, run: Any) -> list[dict[str, Any]]:
    """The run's jobs; none when the forge cannot list them (the verdict stands without its rows)."""
    try:
        return jobs_of(api(o_r, "GET", f"actions/runs/{run}/jobs", {"per_page": 100}))
    except Exception:
        return []


def jobs_of(answer: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The jobs of a run's jobs page (None, or an answer without `jobs`: none)."""
    jobs: list[dict[str, Any]] = (answer or {}).get("jobs") or []
    return jobs


def remote_progressed(o_r: str, rem: Any, status: Any, run: Any, now: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(the record with the progress of a run still going, its jobs): the jobs are the progress mark and the verdict."""
    jobs = []
    if status in ("queued", "running", "waiting", "in_progress"):
        jobs = jobs_of(api(o_r, "GET", f"actions/runs/{rem['run']}/jobs", {"per_page": 100}))
        if rem.get("job_bounds") is None:
            rem["job_bounds"] = remote_read_bounds(o_r, rem["tip"], now)
        rem = remote_progress(rem, run, jobs, now, rem["job_bounds"])
        rem["jobs"] = remote_jobs_summary(jobs)
    return rem, jobs


def remote_run_found(o_r: str, rem: Any) -> Any:
    """The run agentctl's own push started, found by its workflow, branch and tip, or None."""
    # listing: none -- the run agentctl's own push started is found by its workflow, branch and tip (A LISTING IS
    # NEVER PROOF OF ABSENCE, forge.py); the newest 50 of a busy repo left it out
    hit = forge_find_run(o_r, REMOTE_WORKFLOW, rem["branch"], rem["tip"])
    if hit:
        return hit
    # a forge whose runs API ignores the filters: the newest 50, as before, as a floor
    # listing: the floor only; not found in it is "not started yet", bounded by REMOTE_START, never "none"
    at_tip = runs_at_tip(forge_actions_runs(o_r, workflow=REMOTE_WORKFLOW, limit=50), rem["branch"], rem["tip"])
    return at_tip[0] if at_tip else None


def remote_decided_by_jobs(o_r: str, rem: Any, run: Any, name: str, jobs: Any, now: float) -> Any:
    """The record with the verdict its verdict jobs give while the run still runs (and what it did not wait for), or as
    it was when they have not decided."""
    if verdict_jobs_unread(rem):
        read_verdict_jobs(o_r, rem)
    decision = jobs_decision(rem, jobs)
    if not decision:
        return rem
    verdict, failed, going = decision
    rem["status"], rem["decided_at"] = verdict, now
    logs = [failed_job_lines(o_r, rem["run"], j) for j in failed]
    rem["out"] = jobs_out(name, verdict, run.get("html_url"), rem["verdict_jobs"], going, logs)
    return rem


def verdict_jobs_unread(rem: dict[str, Any]) -> bool:
    """The record has not read the workflow's verdict jobs (or what they expect) yet."""
    return rem.get("verdict_jobs") is None or rem.get("verdict_expect") is None


def read_verdict_jobs(o_r: str, rem: dict[str, Any]) -> None:
    """Keep on the record the workflow's verdict jobs and what it expects of them."""
    rem["verdict_jobs"], rem["verdict_expect"] = verdict_jobs(o_r, rem["tip"])


def jobs_decision(rem: dict[str, Any], jobs: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]] | None:
    """(verdict, failed jobs, jobs not waited for) once the record's verdict jobs decide the run, else None (no verdict
    jobs, or undecided)."""
    if not rem["verdict_jobs"]:
        return None
    verdict, failed, going = jobs_verdict(jobs, rem["verdict_jobs"], rem["verdict_expect"])
    return None if verdict is None else (verdict, failed, going)


def failed_job_lines(o_r: str, run: int | str, job: dict[str, Any]) -> list[str]:
    """A failed job's heading and its log's relevant lines, else (a runner lost, no log stored) GitHub's annotation."""
    logged = job_log_lines(o_r, run, {**job, "databaseId": job.get("id")}, 25)
    return [f"-- {job.get('name', '?')}"] + (logged or runner_lost_notes(o_r, [job]))


def jobs_out(name: str, verdict: str, html_url: object, verdict_jobs_: Sequence[str], going: list[dict[str, Any]], logs: list[list[str]]) -> str:
    """The text of a verdict the verdict jobs gave: success naming the jobs (and those not waited for), or the failure
    with the failed jobs' lines."""
    if verdict == "success":
        rest = f"; not waited for: {', '.join(j.get('name', '?') for j in going)}" if going else ""
        return f"{name}: success (its verdict jobs: {', '.join(verdict_jobs_)}{rest})"
    return "\n".join([f"{name} failed: {html_url}"] + [line for job in logs for line in job])


def remote_decided_by_run(o_r: str, rem: Any, run: Any, name: str, status: Any, now: float, jobs: Any = ()) -> None:
    """Record the verdict of a finished run (its conclusion) on rem, with a failed run's relevant log lines -- and, for a
    failed job that stored no log (its runner was lost), GitHub's annotation saying so."""
    rem["status"], rem["decided_at"] = status, now
    if status == "failure":
        lines, unreadable = failed_log_lines(o_r, rem["run"])
        lost = runner_lost_notes(o_r, unlogged_failed_jobs(jobs, lines))
        rem["out"] = failed_run_out(name, run.get("html_url"), lines, unreadable, lost)
    else:
        rem["out"] = finished_run_out(name, rem["run"], status)


def failed_log_lines(o_r: str, run: int | str) -> tuple[dict[str, list[str]], str]:
    """(the failed log's relevant lines by job, ""), else ({}, a note saying the log could not be read)."""
    try:
        return relevant_lines(fetch_failed_log(o_r, run), 25), ""
    except Exception as ex:
        return {}, f"(its failed log could not be read: {str(ex)[:120]})"


def unlogged_failed_jobs(jobs: Sequence[dict[str, Any]], logged: Collection[str]) -> list[dict[str, Any]]:
    """The failed jobs whose name no log lines came back for."""
    return [j for j in jobs if j.get("conclusion") in JOB_FAILED and j.get("name") not in logged]


def failed_run_out(name: str, html_url: object, lines: dict[str, list[str]], unreadable: str, lost: list[str]) -> str:
    """A failed run's text: its link, each job's relevant lines (or the note that the log was unreadable), the lost runners' notes."""
    out = [f"{name} failed: {html_url}"]
    for job, ls in lines.items():
        out += [f"-- {job}"] + ls
    if unreadable:
        out.append(unreadable)
    return "\n".join(out + lost)


def finished_run_out(name: str, run: object, status: str) -> str:
    """The text of a run that ended other than failed: its success, or its status."""
    return f"{name}: success" if status == "success" else f"{REMOTE_WORKFLOW} run {run} {status}"


def remote_check_polled(o_r: str, e: Any, rem: Any, clock: Any, st: Any, d: str | None, notice: Any = None) -> Any:
    """The remote record after one read of GitHub: a found run recorded as the dispatch's, a changed record saved, and the
    caller's `notice(o_r, rem, now)` told of it (runnerwait.runner_wait_alert: a job queued for a runner far too long)."""
    try:
        new = remote_poll(o_r, rem, clock.time())
        if new.get("run") is not None and rem.get("run") is None:
            try:
                save_dispatch({"branch": rem["branch"], "run_id": new["run"]})
            except OSError as exc:
                print_error(f"remote dispatch not saved ({str(exc)[:160]})")
        if new != rem:
            rem = new
            save_remote(d, e, rem, st)
        if notice:
            notice(o_r, rem, clock.time())
    except Terminated:
        raise
    except (Exception, SystemExit) as ex:  # GitHub down for a while: keep reading until the bound
        print_error(f"remote check of {e['id']}: {str(ex)[:160]}")
    return rem
