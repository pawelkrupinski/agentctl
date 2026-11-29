# agentctl, part `runsigs`: a run's failure signatures: each failed job's cause and signature, saved per run, read again only as far as its budget
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
import os
from contextlib import suppress
from typing import Any
from agentctl.statefile import note_failure, read_record, write_json
from agentctl.clock import epoch_now
from agentctl.timefmt import ts
from agentctl.workflows import STEP_TIMED_OUT
from agentctl.classify import (
    CREDENTIAL_STEP, INFRA_LOG, KEY_REFUSED_LOG, NOISE, NOT_A_FAILURE, RUNNER_FAILED, SETUP_STEP, STRONG,
    UNKNOWN_LOG, WEAK, classify_job, log_verdict_version, norm_line)
from agentctl.forge import RED_CONCLUSIONS
from agentctl.joblog import (
    ANNOTATION, DRIFT_LINE, FLIP_HEADER, FLIP_KEY_MAX, FLIP_ROW, FLIP_TAKES, choose_job_lines, drift_key,
    failed_jobs_log, flip_key_line, flip_listings, job_log_lines, relevant_lines, step_window_lines)
from agentctl.ciwhy import VERDICT_COMPLETE_JOB, job_is_phantom, job_is_verdict_report, jobs_no_verdict, resolve_run
from agentctl.runexplain import explain_run_jobs, run_failed_attempt, run_failed_jobs
from agentctl.paths import reds_dir
from agentctl.ciruns import CiRuns


def signature(workflow, job, line):
    import hashlib
    return hashlib.sha1(f"{workflow}\0{job}\0{norm_line(line)}".encode()).hexdigest()[:12]


def cause_of(job, line):
    """A failure's CAUSE across workflows (the owner, 2026-10-27: one sparse-checkout failure hit findings report #2049,
    live drift #2051 and lean vs whole #2050): its job and normalized first error line, no workflow. None without a
    line (an empty-log job says nothing about its cause)."""
    return signature("*", job, line) if norm_line(line) else None


def causes_of(sigs: Any) -> Any:
    """The distinct causes of a run's signatures."""
    return {cause_of(x["job"], x["line"]) for x in sigs} - {None}


def known_run_causes() -> Any:
    """{run number or id: {causes}} of every run whose signatures are cached (reds/runsig), and `wf:<number>`: its workflow."""
    out = {}
    for p in glob.glob(reds_dir("runsig", "*.json")):
        rec = read_record(p)
        if not rec:
            continue
        cs = causes_of(rec.get("sigs") or [])
        for n in (rec.get("run"), rec.get("number")):
            if n is not None:
                out.setdefault(str(n), set()).update(cs)
        out.setdefault(f"wf:{rec.get('number')}", set()).add(rec.get("workflow"))
    return out


def learn_run_causes(o_r: Any, missing: Any, out: Any, *, runs: CiRuns) -> None:
    """Look up the runs `missing` once (those not looked up before and still red) and add their causes to `out`; a run that
    gave none is remembered as tried."""
    tried = read_record(reds_dir("unknown-runs.json")) or {}
    for v in missing:
        if v in tried:
            continue
        name, r = resolve_run(o_r, v, runs=runs)
        if r is not None and r.get("status") == "completed" and r.get("conclusion") in RED_CONCLUSIONS:
            with suppress(Exception, SystemExit):
                sigs = run_sigs(o_r, r, name)
                cs = causes_of(sigs)
                for n in run_names(r):
                    out.setdefault(n, set()).update(cs)
                continue
        tried[v] = ts()
    with suppress(OSError):
        write_json(reds_dir("unknown-runs.json"), tried)


def name_causes(o_r=None, values=(), *, runs):
    """{run number or id: {causes}} from every run whose signatures are known (reds/runsig), plus, with o_r, the runs
    `values` name that are not known yet (looked up once, then cached like any run)."""
    out = known_run_causes()
    missing = [v for v in values if v not in out and v.isdigit()]
    if o_r and missing:
        learn_run_causes(o_r, missing, out, runs=runs)
    return out


def run_names(r: dict[str, Any]) -> set[str]:
    return {str(x) for x in (r.get("number"), r.get("databaseId")) if x not in (None, "")}


# THE CLASSIFIER'S VERSION (review 2026-11-26, B F8): what a cached signature was judged by -- its KIND (classify_job
# and every pattern it reads) and its LINE, the red's key (relevant_lines, job_log_lines, choose_job_lines and the
# STRONG / WEAK / NOISE / ANNOTATION patterns). A record of another version is read again (#2426: cached a TEST FAILURE
# before KEY_REFUSED_LOG, `red block` kept reading it; #2406 / #2481 / #2493: one failure cached under three lines, the
# older two from before annotations came first). It was the hash of those functions' SOURCE, so a reformat or a comment
# in any of them -- or moving one, as a restructuring does -- re-read every cached signature from GitHub on the next
# tick. Now it is this number, BUMPED BY THE COMMIT THAT CHANGES A VERDICT RULE; tests/test_classifier_version.py holds
# the rules' digest (verdict_rules_digest) to tests/fixtures/classifier-rules.tsv and fails when the rules changed and
# the version did not.
CLASSIFIER_VERSION = 1


def classifier_version() -> str:
    """The version a cached signature records and is read back by (CLASSIFIER_VERSION)."""
    return f"v{CLASSIFIER_VERSION}"


def verdict_rules() -> list[str]:
    """The verdict rules' text: every pattern and the source of every function a signature's kind and line are judged
    by (what CLASSIFIER_VERSION versions; tests/test_classifier_version.py holds its digest)."""
    import inspect
    return [VERDICT_COMPLETE_JOB.pattern, inspect.getsource(jobs_no_verdict), inspect.getsource(job_is_verdict_report),
            "verdict complete beside a real failure: incomplete", inspect.getsource(classify_job),
            inspect.getsource(job_is_phantom), SETUP_STEP.pattern, INFRA_LOG.pattern, UNKNOWN_LOG.pattern,
            KEY_REFUSED_LOG.pattern, STEP_TIMED_OUT, inspect.getsource(relevant_lines), inspect.getsource(job_log_lines),
            inspect.getsource(choose_job_lines), inspect.getsource(flip_listings),
            inspect.getsource(flip_key_line), inspect.getsource(drift_key), DRIFT_LINE.pattern, FLIP_HEADER.pattern,
            FLIP_ROW.pattern, FLIP_TAKES.pattern, str(FLIP_KEY_MAX), STRONG.pattern, WEAK.pattern, NOISE.pattern,
            ANNOTATION.pattern, NOT_A_FAILURE.pattern, CREDENTIAL_STEP.pattern, RUNNER_FAILED.pattern,
            inspect.getsource(failed_jobs_log), inspect.getsource(step_window_lines), inspect.getsource(run_failed_jobs),
            inspect.getsource(run_failed_attempt), log_verdict_version()]


def verdict_rules_digest() -> str:
    import hashlib
    return hashlib.sha1("\n".join(verdict_rules()).encode()).hexdigest()[:12]


def save_run_sigs(o_r: str, run: dict[str, Any], workflow: str, per_job: Any) -> list[dict[str, Any]]:
    """per_job: [(job, kind, first relevant line)] of a completed red run -> its signatures, cached on disk."""
    sigs = []
    for j, k, l in per_job:
        sigs.append({"job": j, "kind": k, "line": (l or "")[:300], "sig": signature(workflow, j, l)})
    rec = {"run": run.get("databaseId"), "number": run.get("number"), "workflow": workflow, "sigs": sigs,
           "headSha": run.get("headSha"), "classifier": classifier_version()}
    try:
        write_json(reds_dir("runsig", f"{run.get('databaseId')}.json"), rec)
    except OSError as e:
        note_failure("run signatures not written", e)
    return sigs


# A RUN WHOSE LOG WENT UNREAD IS READ AGAIN WITH BACKOFF, never every tick: its answer is kept in runsig-unread/ (never
# runsig/, whose record means a final read to every reader) and re-read after 5 min, then 10, 20, ... at most 2 h.
# 2026-11-11: run 43014208013's failed log ("log not found: 130501277846", a job GitHub has no log for) was re-read 211
# times in 40 min -- gh run view, --log-failed and the job's --log every tick -- until kinowo-lander's 5000/h was spent
# and the gate itself went unread for 20 min.
RUNSIG_UNREAD_FIRST = 300


RUNSIG_UNREAD_MAX = 7200


def _save_unread_sigs(unread_path: Any, unread: Any, rid: Any, workflow: Any, per_job: Any, t: Any) -> Any:
    """The signatures of a run whose log went unread, kept with their backoff (never cached as a verdict)."""
    sigs = [{"job": j, "kind": k, "line": (l or "")[:300], "sig": signature(workflow, j, l)} for j, k, l in per_job]
    tries = int((unread or {}).get("tries") or 0) + 1
    with suppress(OSError):
        write_json(unread_path, {"run": rid, "classifier": classifier_version(), "sigs": sigs, "tries": tries,
                                 "due": t + min(RUNSIG_UNREAD_MAX, RUNSIG_UNREAD_FIRST * 2 ** (tries - 1))})
    return sigs


def _unread_not_due(unread: Any, t: Any) -> Any:
    """Whether the unread record of a run is of this classifier and its backoff is not due yet."""
    return bool(unread and unread.get("classifier") == classifier_version() and t < float(unread.get("due") or 0))


def run_sigs(o_r: str, run: dict[str, Any], workflow: str, now_: float | None = None) -> list[dict[str, Any]]:
    """The signatures of a completed red run: [{job, kind, line, sig}] (cached; explain_run fills the cache). A run whose
    log went unread answers what it last read until its backoff is due (RUNSIG_UNREAD_FIRST)."""
    t = epoch_now() if now_ is None else now_
    rid = run.get("databaseId")
    rec = read_record(reds_dir("runsig", f"{rid}.json"))
    if rec is not None and rec.get("classifier") == classifier_version():
        return list(rec["sigs"])
    unread_path = reds_dir("runsig-unread", f"{rid}.json")
    unread = read_record(unread_path)
    if _unread_not_due(unread, t):
        return list(unread["sigs"])
    lines, _number, per_job = explain_run_jobs(o_r, run, 6)
    if any("LOG UNREADABLE" in l for l in lines):  # a log not read is no verdict: read again when due, never cached
        return list(_save_unread_sigs(unread_path, unread, rid, workflow, per_job, t))
    if unread:
        with suppress(OSError):
            os.remove(unread_path)
    return save_run_sigs(o_r, run, workflow, per_job)
