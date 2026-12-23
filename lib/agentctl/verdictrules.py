# agentctl, part `verdictrules`: the verdict rules a run signature is judged by: their text and the digest the classifier version is held to
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.workflows import STEP_TIMED_OUT
from agentctl.classify import (
    CREDENTIAL_STEP, INFRA_LOG, KEY_REFUSED_LOG, NOISE, NOT_A_FAILURE, RUNNER_FAILED, SETUP_STEP, STRONG,
    UNKNOWN_LOG, WEAK, JobVerdict, RUNNER_LOST_LOG, classify_job, log_verdict_version)
from agentctl.joblog import (
    ANNOTATION, DRIFT_LINE, FLIP_HEADER, FLIP_KEY_MAX, FLIP_ROW, FLIP_TAKES, choose_job_lines, drift_key,
    failed_jobs_log, flip_key_line, flip_listings, job_log_lines, relevant_lines, step_window_lines,
    drift_key_of_log, is_drift_job, whole_log_lines, report_job_lines, lines_per_failed_job,
    annotation_lines)
from agentctl.ciwhy import VERDICT_COMPLETE_JOB, job_is_phantom, job_is_verdict_report, jobs_no_verdict
from agentctl.runexplain import run_failed_attempt, run_failed_jobs


def verdict_rules() -> list[str]:
    """The verdict rules' text: every pattern and the source of every function a signature's kind and line are judged
    by (what CLASSIFIER_VERSION versions; tests/test_classifier_version.py holds its digest)."""
    import inspect
    return [VERDICT_COMPLETE_JOB.pattern, inspect.getsource(jobs_no_verdict), inspect.getsource(job_is_verdict_report),
            "verdict complete beside a real failure: incomplete", inspect.getsource(classify_job),
            inspect.getsource(job_is_phantom), SETUP_STEP.pattern, INFRA_LOG.pattern, UNKNOWN_LOG.pattern,
            KEY_REFUSED_LOG.pattern, STEP_TIMED_OUT, inspect.getsource(relevant_lines), inspect.getsource(job_log_lines),
            inspect.getsource(choose_job_lines), inspect.getsource(flip_listings),
            inspect.getsource(flip_key_line), inspect.getsource(drift_key), inspect.getsource(is_drift_job),
            inspect.getsource(drift_key_of_log),
            inspect.getsource(whole_log_lines), inspect.getsource(report_job_lines),
            inspect.getsource(annotation_lines),
            inspect.getsource(lines_per_failed_job), DRIFT_LINE.pattern, FLIP_HEADER.pattern,
            FLIP_ROW.pattern, FLIP_TAKES.pattern, str(FLIP_KEY_MAX), STRONG.pattern, WEAK.pattern, NOISE.pattern,
            ANNOTATION.pattern, NOT_A_FAILURE.pattern, CREDENTIAL_STEP.pattern, RUNNER_FAILED.pattern,
            inspect.getsource(failed_jobs_log), inspect.getsource(step_window_lines), inspect.getsource(run_failed_jobs),
            inspect.getsource(run_failed_attempt), log_verdict_version(), RUNNER_LOST_LOG.pattern,
            inspect.getsource(JobVerdict)]


def verdict_rules_digest() -> str:
    import hashlib
    return hashlib.sha1("\n".join(verdict_rules()).encode()).hexdigest()[:12]
