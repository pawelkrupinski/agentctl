# agentctl, part `checksync`: THE CHECK HISTORY FROM GITHUB -- the port that reads workflow runs, jobs and a failed job's log, its `gh api` implementation, its in-memory twin, and the sync that turns what GitHub holds into check records
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# GITHUB IS THE SOURCE (the owner, 2026-12-03: "derive from GH if possible"): every check that is a workflow run -- the
# landing check (precommit-check.yml on check/*), the drift checks (identity-takes.yml on measure/ci-lander/*), Main and
# the convergence -- is read from the Actions API, newest first, as far back as `since`, so the history is as complete as
# GitHub keeps it, with no log of ci-runner's parsed. The sync is idempotent (a run's jobs are skipped once a record of
# the run's attempt is in the log) and bounded: CHECK_RUN_BUDGET runs fetched a call, CHECK_LOG_BUDGET failed jobs' logs, paced.
# THE QUOTA (external-api-rate-limits skill): a page of 100 runs is one call, a run's jobs one more, a failed job's log one;
# a pass of the defaults is at most ~(workflows + CHECK_RUN_BUDGET + CHECK_LOG_BUDGET) calls of the lander's 5000 an hour.

import datetime as dt
from typing import Any, Callable, Iterable, Optional, Protocol
from agentctl.checkrecord import CheckRec, hook_step_records, hook_step_times, hook_steps, job_record, refused_step
from agentctl.checklog import CheckLog

CHECK_REPO = "pawelkrupinski/movies"
CHECK_WORKFLOWS = ("precommit-check.yml", "identity-takes.yml", "main.yml", "identity-model-convergence.yml")
CHECK_RUN_BUDGET = 150
CHECK_LOG_BUDGET = 40
CHECK_STEP_LOG_BUDGET = 40  # passing landing jobs' logs read a pass, for their steps' times (apart from the failed jobs' budget)
STEP_WORKFLOW = "precommit-check.yml"  # the workflow whose jobs run the pre-push hook
CHECK_PACE = 0.3  # s between two calls


class CheckRunSource(Protocol):
    """What the sync reads GitHub through: a workflow's completed runs created at or after `since`, a run's jobs (every
    attempt), a failed job's log (None when GitHub no longer has it)."""

    def runs(self, o_r: str, workflow: str, since: float) -> list[CheckRec]: ...

    def jobs(self, o_r: str, run_id: int) -> list[CheckRec]: ...

    def job_log(self, o_r: str, job_id: int) -> Optional[str]: ...

    def changed_paths(self, o_r: str, base: str, head: str) -> Optional[list[str]]: ...

    def commit_tree(self, o_r: str, sha: str) -> Optional[str]: ...


class InMemoryCheckRunSource:
    """A fake with GitHub's shapes: runs by workflow, jobs by run id, logs by job id; counts its calls."""

    def __init__(self, runs: dict[str, list[CheckRec]], jobs: dict[int, list[CheckRec]], logs: Optional[dict[int, str]] = None,
                 diffs: Optional[dict[tuple[str, str], list[str]]] = None, trees: Optional[dict[str, str]] = None) -> None:
        self._runs, self._jobs, self._logs, self._diffs, self._trees = runs, jobs, logs or {}, diffs or {}, trees or {}
        self.calls: list[str] = []

    def runs(self, o_r: str, workflow: str, since: float) -> list[CheckRec]:
        self.calls.append(f"runs {workflow}")
        return [r for r in self._runs.get(workflow, []) if _created(r) >= since]

    def jobs(self, o_r: str, run_id: int) -> list[CheckRec]:
        self.calls.append(f"jobs {run_id}")
        return self._jobs.get(run_id, [])

    def job_log(self, o_r: str, job_id: int) -> Optional[str]:
        self.calls.append(f"log {job_id}")
        return self._logs.get(job_id)


    def changed_paths(self, o_r: str, base: str, head: str) -> Optional[list[str]]:
        self.calls.append(f"compare {base[:7]} {head[:7]}")
        return self._diffs.get((base, head))

    def commit_tree(self, o_r: str, sha: str) -> Optional[str]:
        self.calls.append(f"tree {sha[:7]}")
        return self._trees.get(sha)


def _created(run: CheckRec) -> float:
    return dt.datetime.fromisoformat(str(run.get("created_at")).replace("Z", "+00:00")).timestamp()


def run_records(workflow: str, run: CheckRec, jobs: Iterable[CheckRec], logs: Callable[[CheckRec], Optional[str]]) -> list[CheckRec]:
    """The records of a run's finished jobs; of a failed job's log (`logs(job)`), and of a passing hook job's of the landing
    check, also the hook steps it shows (at their marked times) and the step that refused."""
    out: list[CheckRec] = []
    for job in jobs:
        text = logs(job) if _runs_hook(workflow, job) else None
        steps = hook_steps(text or "")
        rec = job_record(workflow, run, job, refused_step(steps))
        if rec:
            out += [rec, *hook_step_records(rec, steps, hook_step_times(text or ""))]
    return out


def _runs_hook(workflow: str, job: CheckRec) -> bool:
    """Its log shows the hook's steps: a failed job's, and a landing check's `check (...)` job that passed."""
    return job.get("conclusion") == "failure" or (
        workflow == STEP_WORKFLOW and job.get("conclusion") == "success" and str(job.get("name", "")).startswith("check ("))


def _pass(source: CheckRunSource, log: CheckLog, o_r: str, pause: Callable[[float], Any],
          todo: list[tuple[str, CheckRec]], fetch_log: Callable[[CheckRec], Optional[str]]) -> tuple[int, int]:
    """Read each run of `todo` (paced) and keep what it holds a run at a time (a pass cut short keeps what it read): (records read, records new)."""
    read = new = 0
    for i, (workflow, run) in enumerate(todo):
        if i:
            pause(CHECK_PACE)
        got = run_records(workflow, run, source.jobs(o_r, int(run["id"])), fetch_log)
        read, new = read + len(got), new + log.append(got)
    return read, new


def check_sync(source: CheckRunSource, log: CheckLog, since: float, pause: Callable[[float], Any],
               workflows: Iterable[str] = CHECK_WORKFLOWS, o_r: str = CHECK_REPO,
               run_budget: int = CHECK_RUN_BUDGET, log_budget: int = CHECK_LOG_BUDGET,
               step_log_budget: int = CHECK_STEP_LOG_BUDGET) -> dict[str, int]:
    """Append the check records of the runs created at or after `since` that the log lacks (newest first, at most
    run_budget runs and log_budget failed jobs' logs): {runs, records, new, pending}. Run it again to go on."""
    known = log.keys()
    have = {k.split(":")[1] + ":" + k.split(":")[2] for k in known if k.startswith("gh:")}
    todo = sorted((r for w in workflows for r in ((w, x) for x in source.runs(o_r, w, since))
                   if f"{r[1].get('id')}:{int(r[1].get('run_attempt') or 1)}" not in have),
                  key=lambda wr: _created(wr[1]), reverse=True)
    budget = {"failure": log_budget, "success": step_log_budget}

    def fetch_log(job: CheckRec) -> Optional[str]:
        kind = "failure" if job.get("conclusion") == "failure" else "success"
        if budget[kind] <= 0:
            return None
        budget[kind] -= 1
        pause(CHECK_PACE)
        return source.job_log(o_r, int(job["id"]))

    read, new = _pass(source, log, o_r, pause, todo[:run_budget], fetch_log)
    return {"runs": min(len(todo), run_budget), "records": read, "new": new, "pending": max(0, len(todo) - run_budget)}
