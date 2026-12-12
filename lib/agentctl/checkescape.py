# agentctl, part `checkescape`: THE ESCAPE RECORD -- a red of Main (or Identity takes, or the convergence) that a landing check also runs, traced to that check, with the time it took to fix
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# STATS QUALITY (c) (the owner, 2026-12-03): "per landed change, did Main/takes/convergence go red on it, which job, time to
# fix; joined to CHECK_COVERAGE so a red on main traces to the moved check that would have caught it". The recorded reds are
# the check log's own (scope main, branch main: GitHub's job records), so an escape is DERIVED from them and recorded once,
# when its fix is known, as a record of its own (`source: escape`, one per red job and per landing check that runs it):
#   outcome   moved (the check had left the landing path when the job went red: the move let it through) |
#             missed (the check was still on the landing path: it ran, or was not selected, and missed it)
#   ckey      the landing check's coverage key (checkcoverage.CHECK_COVERAGE)
#   check     the Main job that went red; sha the commit it judged; fix_sha the commit of the next pass of that job
#   fixed_after_s   from the red job's end to the end of the passing one
# A red a later pass on the SAME sha answers is a flake of Main, no escape; one with no pass yet waits.

from typing import Iterable
from agentctl.checkcoverage import MOVED_TO_MAIN
from agentctl.checklog import CheckLog
from agentctl.checkrecord import CHECK_REDS, CheckRec
from agentctl.timefmt import iso_epoch

# Which Main / takes / convergence jobs (substrings of the job's name) run each landing check's work again, read from the
# movies workflows 2026-12-06; every key is a CHECK_COVERAGE row that says `main:` (tests hold it).
MAIN_JOBS: dict[str, tuple[str, ...]] = {
    "hook:eslint": ("e2e (corpus)",), "hook:actionlint": ("test (heavy1)",), "hook:drift": ("test (heavy1)",),
    "hook:snapshot": ("test (heavy1)",), "hook:driftguards": ("commit rules",),
    "hook:sbt": ("ci / test (", "ci / e2e (rest)"), "hook:itrest": ("integration-test (rest)",),
    "hook:itidentity": ("test (worker-identity", "integration-test (identity)"),
    "hook:identity": ("test (worker-identity", "integration-test (identity)"),
    "hook:identitydrift": ("takes-drift",), "hook:e2ecorpus": ("e2e (",),
    "job:check (rest)": ("ci / test (", "integration-test (rest)"), "job:check (sbt)": ("ci / test (",),
    "job:check (identity)": ("test (worker-identity", "integration-test (identity)"), "job:drift": ("takes-drift",),
    "job:check (area)": ("test (worker-identity", "integration-test (identity)", "integration-test (rest)", "e2e (corpus)"),
}


def _moved_at(ckey: str) -> float:
    """When the check left the landing path (epoch), infinity for one still on it."""
    day = MOVED_TO_MAIN.get(ckey)
    return iso_epoch(day + "T00:00:00Z") or 0.0 if day else float("inf")


def _fix_of(rows: list[CheckRec], i: int) -> tuple[bool, CheckRec | None]:
    """(answered on the same sha: a flake, the first later pass on another sha) of the red rows[i]."""
    red = rows[i]
    later = [x for x in rows[i + 1:] if x["outcome"] == "pass"]
    same = any(x.get("sha") == red.get("sha") for x in later)
    return same, next((x for x in later if x.get("sha") != red.get("sha")), None)


def _escape(red: CheckRec, fix: CheckRec, ckey: str) -> CheckRec:
    return {"schema": red.get("schema"), "key": f"escape:{red['key']}:{ckey}", "source": "escape", "level": "escape",
            "workflow": red.get("workflow"), "scope": "main", "check": red.get("check"), "id": red.get("id"),
            "sha": red.get("sha"), "branch": red.get("branch"), "run_id": red.get("run_id"), "attempt": red.get("attempt"),
            "start": red.get("start"), "end": red.get("end"), "ckey": ckey, "kind": red["outcome"], "fix_sha": fix.get("sha"),
            "fixed_after_s": round(float(fix.get("end") or 0) - float(red.get("end") or 0), 1),
            "outcome": "moved" if float(red.get("start") or 0) >= _moved_at(ckey) else "missed",
            "duration_s": None, "queue_s": None, "host": red.get("host")}


def _main_jobs(records: Iterable[CheckRec]) -> dict[str, list[CheckRec]]:
    """The GitHub job records of Main's own runs (scope main, branch main) by job name, oldest first."""
    jobs: dict[str, list[CheckRec]] = {}
    for r in records:
        if r.get("scope") == "main" and r.get("branch") == "main" and r.get("level") == "job" and r.get("source") == "gh":
            jobs.setdefault(f"{r.get('workflow')}\t{r.get('check')}", []).append(r)
    return {k: sorted(v, key=lambda r: float(r.get("start") or 0)) for k, v in jobs.items()}


def _job_escapes(rows: list[CheckRec], keys: list[str]) -> list[CheckRec]:
    """The escapes of one Main job's history (oldest first) of the landing checks `keys`: each red with a fix and no flake."""
    out: list[CheckRec] = []
    for i, r in enumerate(rows):
        flake, fix = _fix_of(rows, i)
        if r["outcome"] in CHECK_REDS and fix and not flake:
            out += [_escape(r, fix, k) for k in keys]
    return out


def escape_records(records: Iterable[CheckRec]) -> list[CheckRec]:
    """One record per red Main job whose fix is known (a pass of the job on a later sha), per landing check that runs the job."""
    out: list[CheckRec] = []
    for rows in _main_jobs(records).values():
        name = str(rows[0].get("check"))
        keys = [k for k, patterns in MAIN_JOBS.items() if any(p in name for p in patterns)]
        out += _job_escapes(rows, keys)
    return out


def escape_sync(log: CheckLog) -> list[CheckRec]:
    """Append the escapes the log does not hold yet (idempotent by key); the records appended are returned."""
    records = log.read(0.0)  # read once: the escapes are derived from it and its keys are the ones held
    have = {r["key"] for r in records}
    new = [e for e in escape_records(records) if e["key"] not in have]
    log.append(new)
    return new
