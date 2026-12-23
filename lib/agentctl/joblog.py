# agentctl, part `joblog`: the failed CI jobs' logs: fetched, cut to the failed step, and the lines that say what failed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any, Iterator
from agentctl.procrunner import process_runner
from agentctl.ports import Job
from agentctl.timefmt import iso_epoch
from agentctl.workflows import STEP_TIMED_OUT
from agentctl.classify import ANSI, LOG_TS, NOISE, NOT_A_FAILURE, STRONG, WEAK
from agentctl.forge import forge_argv
from agentctl.forgeapi import forge_env
from agentctl.classify import RUNNER_LOST_LOG, RUNNER_LOST_MARK
from agentctl.forge import gh_json


# A STEP'S SCRIPT IS NO OUTPUT (2026-11-04): the runner echoes each `run:` step's script (cyan bold, `36;1m`) inside a
# `##[group]Run <first line>` ... `##[endgroup]` header, with its shell and env, before running it. precommit-check.yml's
# hook step holds `[ "$rc" != 124 ] || echo "::error::the pre-push checks ran past 80 minutes and were stopped"`, so
# that SOURCE line was a strong `::error::` line in every failed check's verdict -- often its only one, crowding out the
# hook's `! pre-push scripttests FAILED` -- and 69 NOT LANDED in 7 days read as "stopped at the 80-minute cap" while no
# hook step ran past 50 min (273 precommit-check runs). The header block, and any stray echoed line (a --log-failed
# slice can start inside it), is skipped by every reader of a failed log.
STEP_ECHO = re.compile(r"^(?:\S+Z )?(?:\x1b|\^\[)\[36;1m")
STEP_HEADER_MAX = 500  # an unterminated header (a truncated slice) stops hiding lines after this many


def _in_step_header(header: Any, job: Any, line: Any) -> Any:
    """True while `line` of `job` sits in a runner step-script header (above); header tracks each job's open one."""
    if line.startswith("##[group]Run "):
        header[job] = 0
        return True
    if job not in header:
        return False
    header[job] += 1
    if line.startswith("##[endgroup]") or header[job] > STEP_HEADER_MAX:
        header.pop(job)
    return True


def log_entries(log_text: str | None) -> Iterator[tuple[str, str]]:
    """(job, line) of a `gh run view --log` / `--log-failed` output (job<TAB>step<TAB>line, or bare lines: job `?`),
    timestamps and colours off, blank lines and the runner's step-script headers (above) left out."""
    header: dict[str, int] = {}
    for raw in (log_text or "").splitlines():
        parts = raw.split("\t", 2)
        job, line = (parts[0], parts[2]) if len(parts) == 3 else ("?", raw)
        echoed = bool(STEP_ECHO.match(line.lstrip("﻿")))
        line = LOG_TS.sub("", ANSI.sub("", line.lstrip("﻿"))).rstrip()
        if not _in_step_header(header, job, line) and not echoed and line:
            yield job, line


def _line_kind(line: Any) -> Any:
    """"strong" or "weak" for a line that reads as a failure (see relevant_lines), else None."""
    if NOT_A_FAILURE.search(line):
        return None
    if STRONG.search(line) and not re.search(r"Setting level of logger|-INFO in ch\.qos", line):
        return "strong"
    return "weak" if WEAK.search(line) and not NOISE.search(line) else None


def relevant_lines(log_text: str | None, tail: int, strong_jobs: set[str] | None = None):
    """{job: [last `tail` relevant lines]} from `gh run view --log-failed` output (job<TAB>step<TAB>line).
    Strong markers (*** FAILED, [error], ::error::, assertion, exit code) win; plain fail/error words only when a job
    has none, and never from INFO/DEBUG log lines. strong_jobs, a set: the jobs with a STRONG line are added to it."""
    strong: dict[str, list[str]] = {}
    weak: dict[str, list[str]] = {}
    follow: dict[str, int] = {}
    for job, line in log_entries(log_text):
        if follow.get(job):  # the 2 lines after a scalatest `*** FAILED ***` carry its reason
            follow[job] -= 1
            strong.setdefault(job, []).append(line[:300])
            continue
        if "*** FAILED ***" in line:
            follow[job] = 2
        kind = _line_kind(line)
        if kind:
            {"strong": strong, "weak": weak}[kind].setdefault(job, []).append(line[:300])
    if strong_jobs is not None:
        strong_jobs.update(strong)
    return {j: (strong.get(j) or weak.get(j) or [])[-tail:] for j in set(strong) | set(weak)}


# A DRIFT / FLIP ROW'S RED IS ITS LISTINGS (2026-11-01): the first error line of a takes-drift row ("0 divergence(s) ... and
# N flip(s) on the way ... seed S ... reproduce: IdentityDrift uk --seed S") is the same for any listing on any seed, so
# every new unrelated flip was the same red and "refuted" the fixes landed for the earlier ones (#624, a Ladykillers
# flip, marked #595's Dracula fix and #549's slice refuted). The step log names each listing as
# `<venue> | <raw title>: <takes...>` under `## <cc> flips: ...`; the red is keyed by those, not the seed or the count.
DRIFT_LINE = re.compile(r"\b(?:divergence|flip)\(s\)")
# IdentityDrift.scala prints `## <cc> flips: ...` and `## <cc> known flips: ...` (two summary lines), then the rows:
# `      FIXED, remove its row: ...` and `      KNOWN: <row>` (the baseline's: never the red), then each reason's
# `  N listing(s)  flip: <reason>` and its fresh rows `      <venue> | <title>: <film> [<take>] -> ... [seed S]`, <film>
# `none` or `tmdb:N` (#629: `Keswick Alhambra | Scottish Ballet: These Violent Delights: none [1 boot: ...`).
FLIP_HEADER = re.compile(r"^## ([a-z]{2,}(?:-[a-z]+)*)\b(.*)$")
# The differential gate (movies scripts/ci/drift_diff.py, 2026-11-04) prints rows that are never the red too: a flip the
# base shows as well (`pre-existing (backlog): ...`), one the head no longer has (`removed: ...`), a TEMPORARY-listed one
# (`allow-listed (...): ...`), and the nightly explorer's finds (`explored: ...`, scripts/ci/identity-drift-check.sh).
FLIP_ROW = re.compile(r"^\s{4,}(?!FIXED\b|KNOWN:|pre-existing\b|removed:|allow-listed\b|explored:)(\S.*? \| .+)$")
FLIP_TAKES = re.compile(r": (?=(?:none|[a-z]+:\S+) \[|[a-z]+:\S|\[)")
FLIP_KEY_MAX = 5  # listings named in a key; more are a stable hash of the whole set


def flip_listings(log: str) -> list[str]:
    """The sorted set of `cc:venue|title` (lowercased, spaces collapsed) the report of a takes-drift job names: the rows
    under each `## <cc>` header (flips and divergences; never a `KNOWN:` baseline row or a `FIXED,` one)."""
    out, cc = set(), None
    for raw in log.splitlines():
        line = LOG_TS.sub("", ANSI.sub("", raw.split("\t", 2)[2] if raw.count("\t") >= 2 else raw)).rstrip()
        h = FLIP_HEADER.match(line)
        if h:
            cc = h.group(1)
            continue
        m = FLIP_ROW.match(line)
        if m and cc:
            body = re.sub(r"\s*\[seed \d+\]\s*$", "", m.group(1))
            venue, _, rest = body.partition(" | ")
            title = FLIP_TAKES.split(rest, 1)[0]
            out.add(f"{cc}:{' '.join(venue.split())}|{' '.join(title.split())}".lower())
    return sorted(out)


def flip_key_line(listings: list[str]):
    """The red's key line for a set of flipped listings: the listings themselves, or past FLIP_KEY_MAX a stable hash of
    them (letters only: norm_line reads hex runs and digits as noise)."""
    import hashlib
    line = "flips: " + "; ".join(listings)
    if len(listings) <= FLIP_KEY_MAX and len(line) <= 150:
        return line
    h = hashlib.sha1("\n".join(listings).encode()).hexdigest()[:16]
    return f"flips: {len(listings)} listings #" + "".join(chr(ord("g") + int(c, 16)) for c in h)


# A JOB LOG HOLDS ANSI COLOURS, and gh refuses to print a response with terminal escape sequences unless
# --allow-escape-sequences is passed (2026-11-01: #629's flipped listings went unread, LOG UNREADABLE, so it was keyed
# by its seed line and "refuted" the fixes of two other flips). A gh too old to know the flag never refused: without it.
ESCAPE_FLAG = "--allow-escape-sequences"


# gh's refusal of a body with escape sequences (when the flag is missing): never a log, wherever it lands
ESCAPE_REFUSAL = re.compile(r"\A\s*the response contains terminal escape sequences")


def _flag_refused(flag: Any, stderr: Any) -> Any:
    """This gh does not know the escape-sequence flag (so the call is made again without it)."""
    return bool(flag) and "unknown flag" in (stderr or "") and ESCAPE_FLAG in (stderr or "")


def fetch_job_log_api(o_r: str, job_id: int | str):
    """A job's whole log through the REST API (`gh run view --log` can hit stream cancels, and truncates: below); raises
    with stderr. gh's escape-sequence refusal is a failed read, never the log (a 99-byte "log", 2026-11-19)."""
    env = forge_env(o_r)
    flag = [ESCAPE_FLAG]
    for _attempt in (1, 2, 3):
        r = process_runner().run(forge_argv(o_r, "api", *flag, f"repos/{o_r}/actions/jobs/{job_id}/logs"), capture_output=True,
                           text=True, env=env, timeout=300)
        if r.returncode == 0 and not ESCAPE_REFUSAL.match(r.stdout or ""):
            return r.stdout
        flag = [] if _flag_refused(flag, r.stderr) else flag
    raise RuntimeError(failure_line(r.returncode, r.stderr, r.stdout))


def failure_line(returncode: int, *streams: str) -> str:
    """What a failed gh call says: the last line of the first of its output streams that has one, else its exit code."""
    return next((s.strip().splitlines()[-1] for s in streams if s.strip()), f"exit {returncode}")[:200]


def drift_key(o_r: str, job: Job, first_line: str | None):
    """(key line, note) of a failed takes-drift job: the flipped listings' key line, or (None, why) when the job is no
    drift row, or its log was not read ("LOG UNREADABLE": never cached, read again) or names no listing (fallback)."""
    if not is_drift_job(job, first_line):
        return None, None
    try:
        log = fetch_job_log_api(o_r, job["databaseId"])
    except Exception as e:
        return None, (f"      (LOG UNREADABLE: {job['name']}'s flipped listings: {str(e)[:160]}; keyed by its seed line "
                      "like any drift row until they are read, read again next time)")
    return drift_key_of_log(log, job["name"])


def is_drift_job(job: Job, first_line: str | None) -> bool:
    return bool(job.get("databaseId") and first_line and DRIFT_LINE.search(first_line))  # an id to read, a drift first line


def drift_key_of_log(log: str, job_name: str):
    """(key line, note) of a drift job's whole log: the flipped listings' key line, or (None, why) when it names none."""
    found = flip_listings(log)
    if not found:
        return None, f"      (no flipped listing named in {job_name}'s log: keyed by its first error line)"
    return flip_key_line(found), None


def raw_tails(log_text: str, n: int = 3) -> dict[str, tuple[int, list[str]]]:
    """{job: (line count, last n cleaned lines)} of a --log-failed output."""
    out = {}
    for raw in log_text.splitlines():
        parts = raw.split("\t", 2)
        job, line = (parts[0], parts[2]) if len(parts) == 3 else ("?", raw)
        line = LOG_TS.sub("", ANSI.sub("", line)).rstrip()
        cnt, last = out.get(job, (0, []))
        out[job] = (cnt + 1, (last + [line[:200]])[-n:])
    return out


def read_log(o_r: str, *args: str):
    """A log gh serves, read twice at most. A read it failed (the ci-runner actions API resetting or refusing
    the connection under load) raises with its stderr: never an empty log, which ci-why read as a 0-length one, INFRA
    (convergence #2473, run 3656: the takes-drift rows' flip failures handed to a diagnose-only fixer)."""
    env = forge_env(o_r)
    for _attempt in (1, 2):
        r = process_runner().run(forge_argv(o_r, "run", "view", *args), capture_output=True, text=True, env=env, timeout=300)
        if r.returncode == 0:
            return r.stdout
    raise RuntimeError(failure_line(r.returncode, r.stderr))


def fetch_failed_log(o_r: str, run_id: int | str, attempt: int | None = None):
    return read_log(o_r, str(run_id), "--log-failed", *(["--attempt", str(attempt)] if attempt else []))


# GH'S RUN-ZIP LOGS ARE CUT AND UNMAPPED (2026-11-07..19, issues 20261107T063515-8778ed, 20261110T080020-243b55,
# 20261110T090248-247413, 20261105T080337-49c5ae): `gh run view --log-failed` and `--log --job` read the run's log zip,
# which no longer maps a line to its step (every line `UNKNOWN STEP`, so --log-failed prints the WHOLE job log, not the
# failed step's) and stops at ~1.3-2.6 MB: core #934's `it 2/2` read 2090 of 5832 lines and ended mid-compile, before
# its `*** FAILED ***` (UNCLEAR); #939's red was keyed on a PASSING `✓` line of a passed step near the log's head; #799's
# on teardown chatter. A job whose slice gh could not map is read whole through REST (jobs/<id>/logs: the full log) and
# cut to its failed steps by their own start and end times.
UNMAPPED_STEP = "UNKNOWN STEP"
STEP_TS = re.compile(r"^\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)")


def failed_steps(job: Job | None) -> list[dict[str, Any]]:
    return [s for s in (job or {}).get("steps") or [] if s.get("conclusion") in ("failure", "timed_out")]


def _step_windows(steps: Any) -> Any:
    return [(str(s.get("startedAt") or "")[:19], str(s.get("completedAt") or "")[:19], s.get("name") or "?")
            for s in steps if s.get("startedAt") and s.get("completedAt")]


def step_window_lines(log: str | None, steps: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """The lines of a REST job log (`<ts> <line>`) inside the windows of `steps` (startedAt..completedAt, to the
    second): [(step name, line)]; a line with no timestamp goes with the line before it. [] when no step has times."""
    wins = _step_windows(steps)
    if not wins:
        return []
    out, cur = [], None
    for raw in (log or "").splitlines():
        m = STEP_TS.match(raw)
        if m:
            cur = next((n for a, b, n in wins if a <= m.group(1) <= b), None)
        if cur is not None:
            out.append((cur, raw))
    return out


def log_last_ts(log: str | None):
    return next((m.group(1) for m in (STEP_TS.match(l) for l in reversed((log or "").splitlines())) if m), None)


def failed_slice_of(log: str, job: dict[str, Any]) -> tuple[list[str], str | None]:
    """(lines as --log-failed prints them for `job`, note) from its whole REST `log`: its failed steps' windows, or the
    whole log when the steps carry no times. note: why the read falls short (truncated), else None."""
    steps = failed_steps(job)
    picked = step_window_lines(log, steps) or [(steps[0]["name"] if steps else "-", l) for l in log.splitlines()]
    note = None
    ends, done = log_last_ts(log), max((str(s.get("completedAt") or "")[:19] for s in steps), default="")
    end_at, done_at = iso_epoch(ends), iso_epoch(done)
    if end_at is not None and done_at is not None and done_at - end_at > 120:  # the log stops minutes before its failed step ended
        note = f"LOG TRUNCATED: {job['name']}'s log ends {ends}Z, its failed step ended {done}Z"
    return [f"{job['name']}\t{st}\t{l}" for st, l in picked], note


def job_failed_slice(o_r: str, job: dict[str, Any]) -> tuple[list[str], str | None]:
    """(lines as --log-failed prints them for `job`, note) from its whole REST log (failed_slice_of); note also says
    when the read is unread."""
    return failed_slice_of(fetch_job_log_api(o_r, job["databaseId"]), job)


def _failed_log_by_job(o_r: Any, run_id: Any, attempt: Any) -> tuple[dict[str, list[str]], Exception | None]:
    """({job name: its lines} of the run's --log-failed text, None), or ({}, the error) when gh could not read it."""
    try:
        text = fetch_failed_log(o_r, run_id, attempt)
    except Exception as e:
        return {}, e
    return lines_by_job(text), None


def lines_by_job(log_failed: str) -> dict[str, list[str]]:
    """{job name: its lines} of a `--log-failed` text (`<job>\t<step>\t<line>`; a line with no tabs belongs to `?`)."""
    by_job: dict[str, list[str]] = {}
    for raw in log_failed.splitlines():
        parts = raw.split("\t", 2)
        by_job.setdefault(parts[0] if len(parts) == 3 else "?", []).append(raw)
    return by_job


def _gh_left_unmapped(j: Any, mine: Any) -> bool:
    """Whether a job that failed (never a cancelled sibling) has no line gh mapped to one of its steps."""
    mapped = any(r.split("\t", 2)[1] != UNMAPPED_STEP for r in mine if r.count("\t") >= 2)
    failed_ = j.get("conclusion") in ("failure", "timed_out") or failed_steps(j)
    return bool(j.get("databaseId")) and bool(failed_) and not mapped


class _FailedLog:
    """A run's failed log, job by job: gh's own lines of a job it mapped, else the job's log through REST (at most
    MAX_JOB_LOG_FETCHES a run); notes, a list: each job's shortfall is appended."""

    def __init__(self, o_r: Any, notes: Any, read_any: bool) -> None:
        self.o_r, self.notes, self.read_any = o_r, notes, read_any
        self.out: list[str] = []
        self.rest_reads = 0

    def add(self, j: Any, mine: Any) -> None:
        if self.rest_reads >= MAX_JOB_LOG_FETCHES or not _gh_left_unmapped(j, mine):
            self.out += mine
            return
        self.rest_reads += 1
        try:
            lines, note = job_failed_slice(self.o_r, j)
        except Exception as e:
            self.out += mine
            if self.notes is not None and not mine:
                self.notes.append(f"LOG UNREADABLE: {j.get('name')}: {str(e)[:160]}")
            return
        self.out += lines
        self.read_any = True
        if note and self.notes is not None:
            self.notes.append(note)


def failed_jobs_log(o_r: str, run_id: int | str, jobs: list[Job], attempt: int | None = None, notes: list[str] | None = None):
    """The --log-failed text of a run's failed `jobs`, every job gh could not map (its lines all UNKNOWN STEP, or
    none) read through REST instead (above). notes, a list: each job's shortfall is appended."""
    by_job, gh_err = _failed_log_by_job(o_r, run_id, attempt)
    log = _FailedLog(o_r, notes, gh_err is None)
    per_job, unmatched = lines_per_failed_job(jobs, by_job)
    for j, mine in per_job:
        log.add(j, mine)
    log.out += unmatched
    if not log.read_any and gh_err is not None:
        raise gh_err
    return "\n".join(log.out) + ("\n" if log.out else "")


def lines_per_failed_job(jobs: list[Job], by_job: dict[str, list[str]]):
    """([(job, gh's lines of it)], the lines of no job in `jobs`): a name's lines go to its first job only."""
    rest = dict(by_job)
    return [(j, rest.pop(j.get("name", ""), [])) for j in jobs], [line for lines in rest.values() for line in lines]


def fetch_job_log(o_r: str, run_id: int | str, job_id: int | str):
    """A job's whole log: REST's (complete), else gh's run-zip read (cut at ~2 MB, see above)."""
    try:
        return fetch_job_log_api(o_r, job_id)
    except Exception:
        return read_log(o_r, str(run_id), "--log", "--job", str(job_id))


ANNOTATION = re.compile(r"::error\b[^:]*::")
MAX_JOB_LOG_FETCHES = 5


def annotation_lines(clean: Any, tail: Any) -> Any:
    """A job log's `::error` annotations (its step timeout first), at most `tail`; None when it has none."""
    notes = [l[:300] for l in clean if ANNOTATION.search(l)]
    timed = [l[:300] for l in clean if STEP_TIMED_OUT in l]  # past the failed step's slice, in the reap step's
    if not (notes or timed):
        return None
    return (timed[-1:] + [n for n in notes if n not in timed])[:tail]


def job_log_lines(o_r: str, run_id: int | str, job: Job | str, tail: int, unread: list[str] | None = None, annotated: list[bool] | None = None) -> list[str]:
    """Relevant lines from a job's WHOLE log. The per-step slices (what --log-failed prints) are shifted by a
    few lines from the stored log, so a failed step's slice can hold only its neighbours' checkout/cache lines while
    its `::error` annotation and output sit just past it (run 1988, takes (united-kingdom)). `::error` annotations
    first, else the strong/weak markers. `unread` hears a failed read's error, `annotated` whether the lines are annotations."""
    if not isinstance(job, dict) or not (jid := job.get("databaseId")):
        return []
    log, error = read_job_log(o_r, run_id, jid)
    return report_job_lines(log, error, job.get("name", "?"), tail, unread, annotated)


def report_job_lines(log: str | None, error: str | None, name: str, tail: int, unread: list[str] | None, annotated: list[bool] | None) -> list[str]:
    """A read job log's lines (a read `error` goes to `unread`); `annotated` hears whether they are annotations."""
    if error is not None:
        if unread is not None:
            unread.append(error)
        return []
    lines, was_annotated = whole_log_lines(log, name, tail)
    if annotated is not None:
        annotated.append(was_annotated)
    return lines


def read_job_log(o_r: str, run_id: int | str, job_id: int | str) -> tuple[str | None, str | None]:  # (log, None) or (None, why)
    try:
        return fetch_job_log(o_r, run_id, job_id), None
    except Exception as e:
        return None, str(e)


def whole_log_lines(log: str | None, name: str, tail: int) -> tuple[list[str], bool]:
    """(relevant lines, whether they are the log's annotations or step timeout) of a job's whole log."""
    clean = [l for _job, l in log_entries(log)]
    lines = annotation_lines(clean, tail)
    if lines is not None:
        return lines, True
    return relevant_lines("\n".join(f"{name}\t-\t{l}" for l in clean), tail).get(name, []), False


def choose_job_lines(slice_lines: list[str], slice_strong: bool, whole: list[str], whole_annotated: bool):
    """A failed job's lines -- its red's KEY is the first. A STRONG line in the failed step's slice wins; else the job's
    own `::error` annotations (read from its whole log); else the slice's WEAK lines; else the whole log's. One failure,
    three reds (Verify scrape recording, GermanyConvergenceSpec serving Bambi '(1989)' as a B-Movie): the slice's weak
    lines came first, so #2406 was keyed by a `WARN FallbackHttpFetch ... All 2 backends failed` line, #2481 by an
    `enrichment-fixtures: FileNotFoundException`, and only #2493 (an empty slice) by its `::error
    title=GermanyConvergenceSpec...` annotation: the waiting `Fixes-Red: 2406` fix never reached #2493's red."""
    if slice_strong:
        return slice_lines
    if whole_annotated and whole:
        return whole
    return slice_lines or whole


def _job_lines(o_r: Any, run_id: Any, jd: Any, per: Any, tail: Any, may_fetch: Any) -> Any:
    """(the relevant lines of one failed job, whether a log fetch was spent on it)."""
    lines = lines_of(per, job_name(jd))
    if lines or not may_fetch or not isinstance(jd, dict):
        return lines, False
    return job_log_lines(o_r, run_id, jd, tail), True


def job_name(job: dict[str, Any] | str) -> str:
    """The name of a failed job given as a dict (name, databaseId) or as its name."""
    return job["name"] if isinstance(job, dict) else job


def lines_of(per: dict[str, list[str]], job: str) -> list[str]:
    """The relevant lines `per` holds for a job: under its name, else under a name that contains it or is contained."""
    return per.get(job) or next((v for k, v in per.items() if k in job or job in k), [])


def _failure_head(job: Any, lines: Any) -> Any:
    if not lines:
        return f"  -- {job}: no FAILED/error/assert line in its log (0-length log or setup failure? see `agentctl ci-why`)"
    return f"  -- {job}: last {len(lines)} relevant line(s)"


def failure_detail(o_r: Any, run_id: Any, failed: Any, tail: Any) -> list[str]:
    """failed: job dicts (name, databaseId) or names."""
    if not failed or tail <= 0:
        return []
    try:
        per = relevant_lines(failed_jobs_log(o_r, run_id, [j for j in failed if isinstance(j, dict)]), tail)
    except Exception as e:
        return [f"  (could not read the failed log: {e})"]
    out, fetched = [], 0
    for jd in failed:
        lines, spent = _job_lines(o_r, run_id, jd, per, tail, fetched < MAX_JOB_LOG_FETCHES)
        fetched += spent
        out.append(_failure_head(job_name(jd), lines))
        out += [f"     {l}" for l in lines]
    return out


def job_annotations(o_r: str, job: Any) -> list[str]:
    """The failure-level check-run annotations of a job (GitHub's own words for a job with no log: `The job was not
    acquired by Runner of type hosted ...`, iOS #526), [] when none or unread."""
    jid = job.get("databaseId")
    if not jid:
        return []
    try:
        notes = gh_json(o_r, "api", f"repos/{o_r}/check-runs/{jid}/annotations") or []
    except (Exception, SystemExit):
        return []
    return [m for m in (failure_message(a) for a in notes) if m is not None]


def runner_lost_notes(o_r: str, jobs: list[Any]) -> list[str]:
    """`RUNNER LOST: <GitHub's annotation> (job, runner)` for each REST job (id, name, runner_name) whose failure annotation
    says its runner went away: a lost runner stores no log, so the annotation is all a check's output can hold of it
    (queueinfra's INFRA_CHECK_FAILURE reads these lines: the change is checked again, never rejected)."""
    notes = []
    for j in jobs:
        notes += runner_lost_lines(j, job_annotations(o_r, {"databaseId": j.get("id")}))
    return notes


def runner_lost_lines(job: dict[str, Any], annotations: list[str]) -> list[str]:
    """`RUNNER LOST: <annotation> (job, runner)` for each of a REST job's failure annotations saying its runner went away."""
    return [f"{RUNNER_LOST_MARK}{said} (job {job.get('name', '?')}, runner {job.get('runner_name') or 'unnamed'})"
            for said in annotations if RUNNER_LOST_LOG.search(said)]


def failure_message(a: Any) -> str | None:
    """A failure-level annotation's words, None for any other annotation."""
    if not isinstance(a, dict) or a.get("annotation_level") != "failure" or not (a.get("message") or a.get("title")):
        return None
    return str(a.get("message") or a.get("title") or "").strip()[:300]
