# agentctl, part `runexplain`: one run explained: its failed jobs and attempts, their annotations, jobs never created and GitHub's incidents then
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import base64
import datetime as dt
import json
import urllib.request
from typing import Any, Optional
import re
from agentctl.storeknobs import knob_githubstatus_url
from agentctl.core import print_error
from agentctl.workflows import STEP_TIMED_OUT, workflow_jobs
from agentctl.classify import (
    CAPACITY_KIND, RUNNER_LOST_KIND, RUNNER_LOST_LOG, SETUP_STEP, classify_job, job_log_verdict)
from agentctl.runqueue import queue_full
from agentctl.paths import tilde
from agentctl.forgeapi import GH_CLI
from agentctl.forge import RED_CONCLUSIONS, gh_json, runner_queue
from agentctl.joblog import (
    MAX_JOB_LOG_FETCHES, choose_job_lines, drift_key, failed_jobs_log, failed_steps, job_annotations,
    job_log_lines, log_entries, raw_tails, read_job_log, relevant_lines)
from agentctl.ciwhy import commit_line, job_is_verdict_report, jobs_no_verdict, timed_out_jobs


RUN_VIEW_FIELDS = "jobs,headSha,url,number,status,conclusion,workflowName,workflowDatabaseId,attempt,createdAt,updatedAt"


GhJson = dict[str, Any]  # gh's JSON: a run view, a job, a step, an incident


def run_failed_jobs(d: GhJson) -> list[GhJson]:
    """The failed jobs of a run view. A completed run's job GitHub left undecided (status in_progress, conclusion null:
    core #767, 2026-11-04) is failed when one of its steps failed."""
    done = d.get("status") == "completed"
    return [j for j in d.get("jobs") or [] if j.get("conclusion") in RED_CONCLUSIONS
            or (done and not j.get("conclusion") and failed_steps(j))]


def run_failed_attempt(o_r: str, rid: Any, d: GhJson) -> tuple[GhJson, Optional[int]]:
    """(the run view to explain, its attempt when not the latest). THE FAILED ATTEMPT, NOT THE LATEST (issues
    20261108T070310-133a19, 20261119T024846-892cf2): a rerun replaces the run's jobs with its own -- green, or still
    running -- so the failure that made the red is read from the newest earlier attempt that has one."""
    latest = int(d.get("attempt") or 1)
    if run_failed_jobs(d) or latest <= 1:
        return d, None
    for n in range(latest - 1, 0, -1):
        try:
            dn = gh_json(o_r, "run", "view", str(rid), "--attempt", str(n), "--json", RUN_VIEW_FIELDS)
        except (Exception, SystemExit) as e:
            print_error(f"could not read run {rid}'s attempt {n}: {str(e)[:160]}")
            return d, None
        if run_failed_jobs(dn) or dn.get("conclusion") in RED_CONCLUSIONS:
            return dn, n
    return d, None


def jobs_never_created(wf_jobs: list[GhJson], run_jobs: list[GhJson]) -> list[str]:
    """The names of the workflow's jobs (remote.workflow_jobs) the run has no job of (a matrix's or a called
    workflow's jobs start with the job's name; a name built from an expression is matched by what precedes it)."""
    names = [str(j.get("name") or "") for j in run_jobs]
    missing = []
    for wj in wf_jobs:
        key = str(wj.get("name") or "").split("${{")[0].strip()
        if key and not any(n == key or n.startswith(key + " ") for n in names):
            missing.append(wj["name"])
    return missing


def github_incidents(since: Any, until: Any) -> list[str]:
    """githubstatus.com incidents naming Actions that overlap since..until (+1 h): ['<name> (<shortlink>)']; [] when
    unread ($AGENTCTL_GITHUBSTATUS_URL names another source; empty turns it off)."""
    url = knob_githubstatus_url()
    if not url or not since:
        return []
    return actions_incident_lines(read_incidents(url), since, until)


def read_incidents(url: str) -> list[GhJson]:
    """The incidents the status page at url lists; [] when it cannot be read."""
    try:
        with urllib.request.urlopen(url, timeout=8) as f:
            return json.load(f).get("incidents") or []
    except (Exception, SystemExit):
        return []


def actions_incident_lines(incidents: list[GhJson], since: str, until: str | None) -> list[str]:
    """['<name> (<shortlink>)'] of the incidents naming Actions that overlap since..until (+1 h); [] when a bound is no time."""
    try:
        lo = dt.datetime.fromisoformat(str(since).replace("Z", "+00:00"))
        hi = dt.datetime.fromisoformat(str(until or since).replace("Z", "+00:00")) + dt.timedelta(hours=1)
    except ValueError:
        return []
    return [f"{i.get('name')} ({i.get('shortlink') or i.get('id')})" for i in incidents if actions_incident_in(i, lo, hi)]


def actions_incident_in(i: GhJson, lo: dt.datetime, hi: dt.datetime) -> bool:
    """The incident names Actions (itself or a component) and was open some time in lo..hi; False when unreadable."""
    words = " ".join([str(i.get("name"))] + [str(c.get("name")) for c in i.get("components") or []])
    try:
        start = dt.datetime.fromisoformat(str(i.get("created_at")))
        end = dt.datetime.fromisoformat(str(i["resolved_at"])) if i.get("resolved_at") else None
    except (ValueError, KeyError):
        return False
    return "Actions" in words and start <= hi and (end is None or end >= lo)


def never_created_lines(o_r: str, d: GhJson) -> tuple[str, str]:
    """(job label, why) when every job a failed run created passed: GitHub failed the run itself (core #911,
    2026-11-09: promote-image never created during an Actions incident). The jobs the workflow file at the run's
    commit names that the run lacks, and the githubstatus.com Actions incidents of its window."""
    missing = []
    try:
        missing = jobs_never_created(workflow_jobs(workflow_text(o_r, d)), d.get("jobs") or [])
    except (Exception, SystemExit) as e:
        print_error(f"could not read run's workflow file ({str(e)[:120]})")
    return never_created_report(missing, github_incidents(d.get("createdAt"), d.get("updatedAt")))


def workflow_text(o_r: str, d: GhJson) -> str:
    """The workflow file of a run at the run's commit ("" when the workflow has no path)."""
    path = workflow_path(gh_json(o_r, "api", f"repos/{o_r}/actions/workflows/{d['workflowDatabaseId']}"))
    body = gh_json(o_r, "api", f"repos/{o_r}/contents/{path}?ref={d.get('headSha')}") if path else {}
    return decoded_content(body)


def workflow_path(workflow: Optional[GhJson]) -> Optional[str]:
    """The path of the workflow file in gh's workflow object (None when it has none)."""
    return (workflow or {}).get("path")


def decoded_content(body: Optional[GhJson]) -> str:
    """The text of a file in gh's contents object (base64; "" when it has none)."""
    return base64.b64decode((body or {}).get("content") or "").decode(errors="replace")


def never_created_report(missing: list[str], incidents: list[str]) -> tuple[str, str]:
    """never_created_lines' (job label, why) over what was read: the jobs the run lacks and the incidents of its window."""
    why = ("GitHub-side: every job the run created passed, yet the run failed"
           + (f"; never created: {', '.join(missing)}" if missing else "; a job GitHub never created?")
           + (f"; githubstatus: {'; '.join(incidents)}" if incidents else "") + " -- not a code red")
    label = f"never created: {', '.join(missing)}" if missing else "run failed with every job green"
    return label, why


def explain_run(o_r: str, run: GhJson, tail: int, repo: Optional[str] = None) -> tuple[list[str], Any]:
    """Lines explaining one red run: commit, failed jobs, their log tails, infra vs test."""
    lines, num, _per_job = explain_run_jobs(o_r, run, tail, repo)
    return lines, num


def explain_run_jobs(o_r: str, run: GhJson, tail: int, repo: Optional[str] = None) -> tuple[list[str], Any, list[Any]]:
    """(lines, run number, [(failed job, infra|unclear|test, its first relevant line)])."""
    x = RunExplanation(o_r, run, tail)
    lines = x.header(repo)
    for j in x.failed:
        lines += x.job(j)
    lines += x.never_created()
    x.add_unread_notes(lines)
    lines.insert(0, f"  verdict: {x.verdict(lines)}")
    return lines, x.num, x.per_job


def first_line_or_step(jl: list[str], bad: list[GhJson]) -> str:
    """What names a failed job in its red key when it has no key line: its first error line, else its failing step."""
    return jl[0] if jl else (f"step failed: {bad[0]['name']}" if bad else "")


def job_report_lines(name: str, kind: str, why: str, jl: list[str], key_line: Optional[str], notes: list[Optional[str]]) -> list[str]:
    """One failed job's report: its kind and why, its red key, its error lines and the notes (drift's, the log's)."""
    lines = [f"  [{kind}] {name}: {why}"] + ([f"      red key: {key_line}"] if key_line else [])
    return lines + [f"      {l}" for l in jl] + [x for x in notes if x]


def any_job_started(d: GhJson) -> bool:
    """Whether a runner picked up any job of run d."""
    return any(j.get("startedAt") for j in d.get("jobs") or [])


def cancelled_jobs(jobs: Optional[list[GhJson]]) -> list[GhJson]:
    """The first MAX_JOB_LOG_FETCHES cancelled jobs of a run's job list."""
    return [j for j in jobs or [] if j.get("conclusion") == "cancelled"][:MAX_JOB_LOG_FETCHES]


def failed_step_list(j: GhJson) -> list[GhJson]:
    """The steps of job j that failed or timed out."""
    return [st for st in j.get("steps") or [] if st.get("conclusion") in ("failure", "timed_out")]


def is_setup_failure(bad: list[GhJson]) -> bool:
    """Whether the first failed step of `bad` is a setup step."""
    return bool(bad) and bool(SETUP_STEP.search(bad[0]["name"]))


NO_VERDICT = ("NO VERDICT (an incomplete run: only `verdict complete` failed -- a takes or takes-drift row was "
              "skipped, cancelled or missing; not a test failure, no fixer: the next complete run decides)")


class RunExplanation:
    """One red run read: its failed attempt, its failed log, each failed job explained (the job-log fetches they share
    capped at MAX_JOB_LOG_FETCHES), the kinds they add up to and the run's verdict."""

    def __init__(self, o_r: str, run: GhJson, tail: int) -> None:
        self.o_r, self.run, self.tail = o_r, run, tail
        self.rid = run["databaseId"]
        self.latest = gh_json(o_r, "run", "view", str(self.rid), "--json", RUN_VIEW_FIELDS)
        self.d, self.attempt = run_failed_attempt(o_r, self.rid, self.latest)
        self.num = self.d.get("number") or run.get("number")
        self.failed = run_failed_jobs(self.d)
        self.annotated = self._annotated_cancelled()
        self.unread: list[str] = []  # why the failed log, and a job's own, could not be read: no log was read, so none
        self.notes: list[str] = []  # is 0-length
        self.no_verdict = jobs_no_verdict(self.d.get("jobs"))
        self.log = self._failed_log()
        self.strong_jobs: set[str] = set()
        self.per = relevant_lines(self.log, tail, self.strong_jobs)
        self.raws, self.timed = raw_tails(self.log), timed_out_jobs(self.log)
        self.fetched = 0
        self.kinds: list[str] = []
        self.per_job: list[tuple[str, str, str]] = []
        self.regressions: list[str] = []

    def _red_with_no_failed_job(self) -> bool:
        return not self.failed and self.d.get("status") == "completed" and self.d.get("conclusion") in RED_CONCLUSIONS

    def _annotated_cancelled(self) -> dict[str, list[str]]:
        """A cancelled job's (or a log-less failed one's) failure annotations, GitHub's own cause, when no job failed;
        each annotated job counts as failed."""
        annotated: dict[str, list[str]] = {}
        if not self._red_with_no_failed_job():
            return annotated
        for j in cancelled_jobs(self.d.get("jobs")):
            notes_ = job_annotations(self.o_r, j)
            if notes_:
                self.failed.append(j)
                annotated[j["name"]] = notes_
        return annotated

    def _failed_log(self) -> str:
        logged = [j for j in self.failed if j["name"] not in self.annotated]
        if self._no_log_to_read(logged):
            return ""
        try:
            log: str = failed_jobs_log(self.o_r, self.rid, logged, self.attempt, self.notes)
        except Exception as e:
            self.unread.append(str(e))
            print_error(f"could not read run {self.rid}'s failed log: {e}")
            return ""
        return log

    def _no_log_to_read(self, logged: list[GhJson]) -> bool:
        return not logged or self.no_verdict

    def header(self, repo: Optional[str]) -> list[str]:
        lines = [f"  run id {self.rid} (#{self.num}) {self.d.get('url') or self.run.get('url')}",
                 f"  commit {commit_line(self.o_r, self.d.get('headSha') or self.run.get('headSha'), repo)}"]
        if self.attempt:
            lines.append(f"  read attempt {self.attempt}, the failed one: attempt {self.latest.get('attempt')} (the "
                         f"latest) is {self.latest.get('conclusion') or self.latest.get('status')}")
        return lines

    def job(self, j: GhJson) -> list[str]:
        """One failed job's lines, its kind and red key recorded."""
        if self._is_annotated(j):
            return self._annotated_job(j)
        if self._is_incomplete(j):  # reporting, never a failure of the code (see above)
            self.per_job.append((j["name"], "incomplete", ""))
            return [f"  [incomplete] {j['name']}: a takes or takes-drift row was skipped, cancelled or missing"
                    + ("" if self.no_verdict else " -- no verdict of its own: it follows the other failed jobs")]
        return self._logged_job(j)

    def _is_annotated(self, j: GhJson) -> bool:
        return j["name"] in self.annotated

    def _is_incomplete(self, j: GhJson) -> bool:
        return self.no_verdict or job_is_verdict_report(j)

    def _annotated_job(self, j: GhJson) -> list[str]:
        jl = self.annotated[j["name"]]
        kind, why = classify_job(j, jl, (0, []))
        if kind == "test" and not failed_steps(j):  # a job that ran no step tested nothing
            kind = "unclear"
        self.kinds.append(kind)
        self.per_job.append((j["name"], kind, jl[0]))
        return [f"  [{kind}] {j['name']} ({j.get('conclusion')}): {why}"] + [f"      annotation: {l}" for l in jl]

    def _logged_job(self, j: GhJson) -> list[str]:
        jl, strong = self._hook_verdict(j, self.per.get(j["name"]) or [], j["name"] in self.strong_jobs)
        bad = failed_step_list(j)
        setup = is_setup_failure(bad)
        jl, note = self._whole_log(j, jl, strong, setup)
        jl = self._annotations_when_silent(j, jl, setup)
        kind, why, jl = self._classified(j, jl, setup)
        why, note = self._truncated(j["name"], kind, why, note)
        self.kinds.append(kind)
        return self._job_report(j, kind, why, jl, bad, note)

    def _can_fetch(self) -> bool:
        return self.fetched < MAX_JOB_LOG_FETCHES

    def _reads_hook_log(self) -> bool:
        return self._can_fetch() and "precommit" in str(self.d.get("workflowName", "")).lower().replace("-", "")

    def _hook_verdict(self, j: GhJson, jl: list[str], strong: bool) -> tuple[list[str], bool]:
        """A precommit-check job's hook verdict beats a passing subtest's tail."""
        hl = self._hook_lines(j)
        if hl:
            self.fetched += 1
            return hl, True
        return jl, strong

    def _hook_lines(self, j: GhJson) -> list[str]:
        """The hook's verdict lines of job j, none when this run is no precommit-check or the fetch cap is spent."""
        return hook_lines(self.o_r, self.rid, j, self.tail) if self._reads_hook_log() else []

    def _skips_log_read(self, enough: bool) -> bool:
        """No log read when the lines at hand `enough`, or the fetch cap is spent."""
        return enough or not self._can_fetch()

    def _whole_log(self, j: GhJson, jl: list[str], strong: bool, setup: bool) -> tuple[list[str], Optional[str]]:
        """No STRONG line in the step's slice (a shifted slice, or only weak words): the job's own `::error`
        annotations, in its whole log, say what failed. (lines, a note when that log went unread)."""
        if self._skips_log_read(strong or setup):
            return jl, None
        self.fetched += 1
        was = len(self.unread)
        ann: list[bool] = []
        whole = job_log_lines(self.o_r, self.rid, j, self.tail, self.unread, ann)
        note = None
        if jl and len(self.unread) > was:  # keyed by a weak line only because the annotations went unread: never cached
            note = (f"      (LOG UNREADABLE: {j['name']}'s whole log, which holds its ::error annotations: "
                    f"{self.unread[-1][:160]}; read again next time)")
        return choose_job_lines(jl, strong, whole, bool(ann and ann[0])), note

    def _annotations_when_silent(self, j: GhJson, jl: list[str], setup: bool) -> list[str]:
        """No log line at all (0 steps, no runner): GitHub's annotations. A log GitHub does not serve (404: a lost runner
        stores none) is read by them too, but only to say the runner was lost -- any other annotation (`Process completed
        with exit code 1`) says nothing of the cause, so the log stays unreadable."""
        if self._skips_log_read(bool(jl) or setup):
            return jl
        self.fetched += 1
        return self._runner_lost_notes(job_annotations(self.o_r, j))

    def _runner_lost_notes(self, notes: list[str]) -> list[str]:
        """`notes` as they stand, but -- the log unread -- only those saying the runner was lost."""
        return [n for n in notes if RUNNER_LOST_LOG.search(n)] if self.unread else notes

    def _classified(self, j: GhJson, jl: list[str], setup: bool) -> tuple[str, str, list[str]]:
        name = j["name"]
        kind, why = classify_job(j, jl, self.raws.get(name, (0, [])),
                                 name in self.timed or any(STEP_TIMED_OUT in l for l in jl))
        if self.log:  # THE ORDER VERDICT and THE HARNESS (classify.py): what the job's whole log says beyond its first lines
            whole = [l for jn, l in log_entries(self.log) if jn == name]
            kind, why, jl, regression = job_log_verdict(whole, kind, why, jl)
            self.regressions += [name] if regression else []
        if self.unread and not jl and not setup:
            kind, why = "unclear", (f"LOG UNREADABLE ({self.unread[-1]}): no log was read, so nothing says infra or "
                                    f"test -- read `gh run view {self.rid} --log-failed` again; never rerun on this alone")
        return kind, why, jl

    def _truncated(self, name: str, kind: str, why: str, note: Optional[str]) -> tuple[str, Optional[str]]:
        cut = next((n for n in self.notes if n.startswith("LOG TRUNCATED") and f" {name}'s " in f" {n}"), None)
        if cut and kind == "unclear":
            return (f"{cut}: the log was cut short, nothing in it says infra or test -- read again, never rerun on this "
                    "alone"), note or f"      ({cut})"
        return why, note

    def _job_report(self, j: GhJson, kind: str, why: str, jl: list[str], bad: list[GhJson], note: Optional[str]) -> list[str]:
        # a job with no error line is known by its failing STEP (a red is its failing test or step, never its job name)
        key_line, drift_note = drift_key(self.o_r, j, jl[0] if jl else "")
        self.per_job.append((j["name"], kind, key_line or first_line_or_step(jl, bad)))
        return job_report_lines(j["name"], kind, why, jl, key_line, [drift_note, note])

    def never_created(self) -> list[str]:
        """A red run whose every created job passed: GitHub failed the run itself."""
        if not self._red_with_no_failed_job():
            return []
        label, why = never_created_lines(self.o_r, self.d)
        self.kinds.append("infra")
        self.per_job.append((label, "infra", why))
        return [f"  [infra] {label}: {why}"]

    def add_unread_notes(self, lines: list[str]) -> None:
        if set(self.kinds) == {RUNNER_LOST_KIND}:  # the missing log is the finding: a lost runner stores none
            return
        for n in self.notes:
            if n.startswith("LOG UNREADABLE") and not any(n in l for l in lines):
                lines.append(f"      ({n}; read again next time)")

    def verdict(self, lines: list[str]) -> str:
        if self._is_undecided():
            return self._undecided_verdict()
        return self._decided(lines)

    def _is_undecided(self) -> bool:
        """No failed job read and the run still running, or waiting for a runner slot."""
        return not self.kinds and self.d.get("status") not in (None, "completed")

    def _undecided_verdict(self) -> str:
        queued = None if any_job_started(self.d) else queue_full(self.o_r, self.num, runner_queue())
        return queued or f"undecided ({self.d.get('status')})"

    def _decided(self, lines: list[str]) -> str:
        rerun = f"rerun: {tilde(GH_CLI)} run rerun {self.rid} --failed -R {self.o_r}"
        if self.no_verdict:
            return NO_VERDICT
        if any(l.startswith("  [test]") and ": TIMEOUT: " in l for l in lines):
            return "TIMEOUT (a step ran past its own timeout-minutes: a code/config red, not a rerun)"
        if "test" in self.kinds:
            return (f"TEST FAILURE: REGRESSION, not an order dependence ({', '.join(self.regressions)}: the failing tests "
                    "fail in default order too, at the same commit -- a change broke them)") if self.regressions \
                else "TEST FAILURE"
        if "unclear" in self.kinds:
            return (f"UNCLEAR (a failed step logged no FAILED/error line: read `gh run view {self.rid} --log-failed`; "
                    f"if infra, {rerun})")
        return self._infra_verdict(rerun)

    def _infra_verdict(self, rerun: str) -> str:
        if set(self.kinds) == {RUNNER_LOST_KIND}:
            return ("INFRA (runner lost: GitHub's annotation says the runner stopped answering, its log was never stored: "
                    "nothing says the change failed, no red, no fixer -- the red tick reruns the job once, runnercapacity.py)")
        if set(self.kinds) == {CAPACITY_KIND}:
            return ("NO RUNNER (GitHub's hosted pool never gave the job a runner, no step ran: nothing was tested, no red, no "
                    "fixer -- the red tick reruns the job once, runnercapacity.py)")
        return f"INFRA-SHAPED ({rerun})" if self.kinds else "no failed job listed"


HOOK_BLOCK = re.compile(r"blocked by:|pre-push\S* .*FAILED|\u2717|\u2716|^\s*(FAIL\b|\u2500\u2500 FAIL)|\bexpected:|\bactual:")


def hook_lines(o_r: str, run_id: int | str, job: dict[str, Any] | str, tail: int) -> list[str]:
    """A precommit-check run's own verdict: the hook's `blocked by:` line and the failing checks' lines (its `FAIL`
    headers, `✗` rows, expected/actual), not the last lines of a passing subtest further down the log."""
    jid = job.get("databaseId") if isinstance(job, dict) else None  # a name alone has no log to read
    if not jid:
        return []
    log, _error = read_job_log(o_r, run_id, jid)
    return hook_verdict_lines(log, tail) if log else []


def hook_verdict_lines(log: str, tail: int) -> list[str]:
    """The hook's verdict lines of a precommit-check log (none when it holds no `blocked by:` or `pre-push ... FAILED`)."""
    clean = [l for _job, l in log_entries(log)]
    if not any("blocked by:" in l or re.search(r"pre-push\S* .*FAILED", l) for l in clean):
        return []
    hits = [l[:300] for l in clean if HOOK_BLOCK.search(l)]
    return hits[:tail * 4]
