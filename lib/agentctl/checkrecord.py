# agentctl, part `checkrecord`: THE CHECK RECORD -- one immutable row per run of one check (a GitHub job, a precheck step, a pre-push hook step) and how each is read from what GitHub and the precheck logs say
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# CHECK STATISTICS (the owner, 2026-12-03: "add stats for agentctl checks - timings, reds etc"; "derive from GH if
# possible"). A record is written once and never changed, so the log is append-only and a re-read of the same run adds
# nothing (`key`). What is DERIVED from several records (a retry, a flake) is computed by the view (checkview.py), never
# stored: a re-run arrives after the record it supersedes.
#
#   schema      1
#   key         dedupe key: gh:<run>:<attempt>:<job id> | step:<job key>:<hook step> | precheck:<entry>:<step>
#   source      gh (a workflow job) | hook (a pre-push step read from a failed job's log) | precheck (the laptop's fast precheck)
#   level       job | step
#   workflow    the workflow file (precommit-check.yml, identity-takes.yml, main.yml, ...) or `precheck`
#   scope       landing (check/*, measure/ci-lander/*: a change's or batch's own check) | main (everything else) | laptop
#   check       the job's name, the hook step's name or the precheck step's name
#   id          the change or batch id: the branch without `check/`, `measure/ci-lander/`; the queue entry for a precheck
#   sha, branch the commit the check judged and its branch
#   run_id, attempt  the GitHub run and its attempt (a re-run is attempt 2+); null for a precheck
#   start, end, duration_s, queue_s  epochs, seconds run, seconds from created to started (a runner's queue)
#   outcome     pass | red_test (an assertion or test failed) | red_ratchet (a lint, ratchet or rule refused) | infra
#               (runner lost, setup, time cap, environment) | cancelled
#   refused     the step that refused (the pre-push hook step, the precheck step), null otherwise
#   host        the runner (GitHub's runner_name) or the laptop's role
#   label       the runner label the job queued for (movies-check, movies-measure, movies-landing, ubuntu-latest); jobs read before 2026-12-03 have none
#   note        a short why for an infra or red outcome, null otherwise

import re
from typing import Any, Iterable, Optional
from agentctl.timefmt import iso_epoch
from agentctl.classify import ANSI

CHECK_SCHEMA = 1
CHECK_OUTCOMES = ("pass", "red_test", "red_ratchet", "infra", "cancelled")
CHECK_BRANCH_PREFIXES = ("check/", "measure/ci-lander/")
CheckRec = dict[str, Any]

# The pre-push hook prints `▸ pre-push <step> ok (12s)` and `! pre-push <step> FAILED (230s)` for each step it ran.
CHECK_HOOK_STEP = re.compile(r"pre-push (\S+) (ok|FAILED) \((\d+)s\)")
# The precheck prints `precheck <step> PASS|FAIL (N s)`, `PRECHECK UNCHECKED: <step> (N s)` closes a step the bound ended.
PRECHECK_STEP = re.compile(r"^precheck (\S+) (PASS|FAIL) \((\d+) s\)")
PRECHECK_UNCHECKED = re.compile(r"^PRECHECK UNCHECKED: (\S+) \((\d+) s\)")
PRECHECK_TOTAL = re.compile(r"^PRECHECK \w+ \((\d+) s\)")
# A step that REFUSES by a rule (a lint, a ratchet, a lock, a registry) rather than by a failing test of the behaviour.
# A heuristic by name: the hook's `sbt` step runs both specs and the coupling ratchet, and reads as a test.
RATCHET_STEPS = re.compile(r"quality|nosync|shellgate|catalogue|drift$|snapshot|trailer|driftguards|stampcarry|redgate|"
                           r"metricalerts|eslint|lint|rules|gating|baseline|generated|floor|fmt|format|rebase", re.I)
INFRA_TEXT = re.compile(r"runner has received a shutdown signal|lost communication|operation was canceled|"
                        r"no space left|not acquired by runner|self-hosted runner|hosted runner encountered|"
                        r"timeout|timed out|ran past \d+ minutes|resource temporarily|connection reset|could not resolve|rate limit", re.I)
INFRA_CONCLUSIONS = ("timed_out", "startup_failure", "stale")


def check_scope(branch: str) -> str:
    """landing for a change's or batch's own check branch, main for the rest (Main, convergence, scheduled runs)."""
    return "landing" if branch.startswith(CHECK_BRANCH_PREFIXES) else "main"


def check_id(branch: str) -> str:
    """The change or batch id a check branch names (`check/batch-6fc9ee74f8` -> `batch-6fc9ee74f8`); a branch with no
    prefix is its own id."""
    return next((branch[len(p):] for p in CHECK_BRANCH_PREFIXES if branch.startswith(p)), branch)


def hook_steps(log: str) -> list[tuple[str, bool, int]]:
    """(step, ok, seconds) of each pre-push step a job's log shows, in order; escape codes and timestamps do not matter."""
    out = []
    for line in ANSI.sub("", log).splitlines():
        m = CHECK_HOOK_STEP.search(line)
        if m and m.group(1) != "floor":
            out.append((m.group(1), m.group(2) == "ok", int(m.group(3))))
    return out


# The hook prints `▸ pre-push STEP <step> START <epoch>` and `... STEP <step> END <epoch> <ok|FAILED|STALLED>` around each step
# (movies' pre_push_checks.run_one), so a step's start and end are READ from the log, not placed.
STEP_MARK = re.compile(r"pre-push STEP (\S+) (START|END) (\d+(?:\.\d+)?)")


def hook_step_times(log: str) -> dict[str, tuple[float, float]]:
    """(start, end) epochs of each step whose START and END markers the log shows; a step missing either is left out."""
    starts: dict[str, float] = {}
    out: dict[str, tuple[float, float]] = {}
    for line in ANSI.sub("", log).splitlines():
        m = STEP_MARK.search(line)
        if not m:
            continue
        if m.group(2) == "START":
            starts[m.group(1)] = float(m.group(3))
        elif m.group(1) in starts:
            out[m.group(1)] = (starts[m.group(1)], float(m.group(3)))
    return out


def refused_step(steps: Iterable[tuple[str, bool, int]]) -> Optional[str]:
    """The first step of hook_steps that failed, None when none did."""
    return next((s for s, ok, _ in steps if not ok), None)


def step_kind(step: Optional[str]) -> str:
    """red_ratchet for a step named as a lint, ratchet or rule, else red_test (RATCHET_STEPS, a heuristic by name)."""
    return "red_ratchet" if step and RATCHET_STEPS.search(step) else "red_test"


def job_outcome(conclusion: Optional[str], refused: Optional[str] = None, failed_step: Optional[str] = None,
             note: str = "") -> str:
    """A job's outcome. A failure with no failed step at all (the runner went, the job never ran a step) or whose
    annotation names the runner or a time cap is infra; one the hook's refusing step names is that step's kind."""
    if conclusion in ("success", "neutral"):
        return "pass"
    if conclusion == "cancelled":
        return "cancelled"
    if conclusion in INFRA_CONCLUSIONS or (conclusion == "failure" and INFRA_TEXT.search(note or "")):
        return "infra"
    if conclusion == "failure" and failed_step is None and refused is None:
        return "infra"
    return step_kind(refused)


def _failed_step(job: CheckRec) -> Optional[str]:
    return next((s.get("name") for s in job.get("steps") or () if s.get("conclusion") == "failure"), None)


GENERIC_LABELS = ("self-hosted", "linux", "x64", "arm64", "macos")


def runner_label(job: CheckRec) -> Optional[str]:
    """The label that named the runner the job waited for (movies-check, movies-measure, movies-landing, ubuntu-latest): the
    job's first label that is no platform word; None when GitHub lists none."""
    return next((l for l in job.get("labels") or [] if str(l).lower() not in GENERIC_LABELS), None)


def job_record(workflow: str, run: CheckRec, job: CheckRec, refused: Optional[str] = None, note: str = "") -> Optional[CheckRec]:
    """A GitHub job of a run as a record; None for a job that did not run (skipped) or has not finished."""
    if job.get("status") != "completed" or job.get("conclusion") == "skipped":
        return None
    created, start, end = (iso_epoch(job.get(k)) for k in ("created_at", "started_at", "completed_at"))
    branch = str(run.get("head_branch") or "")
    attempt = int(job.get("run_attempt") or run.get("run_attempt") or 1)
    outcome = job_outcome(job.get("conclusion"), refused, _failed_step(job), note)
    return {"schema": CHECK_SCHEMA, "key": f"gh:{run.get('id')}:{attempt}:{job.get('id')}", "source": "gh", "level": "job",
            "workflow": workflow, "scope": check_scope(branch), "check": job.get("name"), "id": check_id(branch),
            "sha": run.get("head_sha"), "branch": branch, "run_id": run.get("id"), "attempt": attempt,
            "start": start, "end": end, "duration_s": _span(start, end), "queue_s": _span(created, start),
            "outcome": outcome, "refused": refused, "host": job.get("runner_name"), "label": runner_label(job), "note": (note or None) and note[:200]}


def _span(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return round(b - a, 1) if a is not None and b is not None and b >= a else None


def hook_step_records(parent: CheckRec, steps: list[tuple[str, bool, int]],
                      times: Optional[dict[str, tuple[float, float]]] = None) -> list[CheckRec]:
    """The pre-push steps of a job as records of their own (level step). A step the log marked (`times`) sits at its own
    start and end; one without markers (a log of the older hook) is timed by the hook and placed back to back from the
    job's start (the hook runs some in parallel: the order is the log's, the duration the hook's own)."""
    out, at = [], parent.get("start")
    for step, ok, secs in steps:
        out.append(_step_record(parent, step, ok, *_placed((times or {}).get(step), at, secs)))
        at = None if at is None else at + secs
    return out


def _placed(marked: Optional[tuple[float, float]], at: Optional[float], secs: int) -> tuple[Optional[float], Optional[float], float]:
    """(start, end, seconds) of a step: its markers' when it has them, else `at` and the hook's own seconds."""
    if marked:
        return marked[0], marked[1], round(marked[1] - marked[0], 1)
    return at, None if at is None else at + secs, float(secs)


def _step_record(parent: CheckRec, step: str, ok: bool, start: Optional[float], end: Optional[float], took: float) -> CheckRec:
    return {**parent, "key": f"step:{parent['key']}:{step}", "source": "hook", "level": "step", "check": step,
            "start": start, "end": end, "duration_s": took, "queue_s": None,
            "outcome": "pass" if ok else step_kind(step), "refused": None if ok else step, "note": None}


def precheck_key_stem(host: str) -> str:
    """A key names its writer, so two hosts never post one event twice (the laptop's, already shipped, keep their shape)."""
    return "precheck:" if host == "sync" else f"precheck:{host}:"


def precheck_records(eid: str, text: str, end: float, host: str, sha: Optional[str] = None) -> list[CheckRec]:
    """The fast precheck's steps from its log (`precheck <step> PASS|FAIL (N s)`), placed back to back so the last one
    ends at `end`. A step the bound ended (`PRECHECK UNCHECKED: <step>`) is infra; a FAIL is red_test when the log shows
    a test runner's failure, else red_ratchet."""
    rows: list[tuple[str, str, int]] = []
    for line in ANSI.sub("", text).splitlines():
        if m := PRECHECK_STEP.match(line):
            rows.append((m.group(1), m.group(2), int(m.group(3))))
        elif m := PRECHECK_UNCHECKED.match(line):
            rows.append((m.group(1), "UNCHECKED", int(m.group(2))))
    tests_failed = bool(re.search(r"\*\*\* FAILED \*\*\*|Tests unsuccessful|^(FAIL|ERROR): ", text, re.M))
    start = end - sum(s for _, _, s in rows)
    out = []
    stem = precheck_key_stem(host)
    for step, verdict, secs in rows:
        outcome = {"PASS": "pass", "UNCHECKED": "infra"}.get(verdict) or ("red_test" if tests_failed else "red_ratchet")
        out.append({"schema": CHECK_SCHEMA, "key": f"{stem}{eid}:{step}", "source": "precheck", "level": "job",
                    "workflow": "precheck", "scope": "laptop", "check": step, "id": eid, "sha": sha, "branch": None,
                    "run_id": None, "attempt": 1, "start": start, "end": start + secs, "duration_s": float(secs),
                    "queue_s": None, "outcome": outcome, "refused": None if outcome == "pass" else step, "host": host,
                    "note": None})
        start += secs
    return out


CHECK_REDS = ("red_test", "red_ratchet")
# Records DERIVED from the others (checkfollowup.py, checkescape.py): never counted as a run of a check.
DERIVED_SOURCES = ("followup", "escape")
