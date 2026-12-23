# agentctl, part `gateexplain`: ci-why's explanations of runs: each red gate run's, with its signatures cached, and one run's
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.forge import RED_CONCLUSIONS
from agentctl.ciruns import CiRuns
from agentctl.runexplain import explain_run, explain_run_jobs
from agentctl.runsigs import run_sigs, save_run_sigs
from agentctl.reportholders import Row
from agentctl.runresolve import run_target


def explain_reds(o_r: str, gate: list[Row], summary: bool, tail: int, repo: Optional[str], now: float) -> dict[str, tuple[list[str], Any]]:
    """Each red gate run's explanation, its signatures cached (run_sigs)."""
    explained = {}
    for name, decided, _newer, _streak in gate:
        if not (decided and decided.get("conclusion") in RED_CONCLUSIONS):
            continue
        if summary:  # THE ONE-LINE SUMMARY NEVER RE-READS A DECIDED RUN'S LOGS (2026-10-29: ci-runner's gate summary
            # read convergence #2473's failed log and five job logs, ~8 s each, every 45 s -- "gate summary: still
            # running after 20 s" at every tick). Its line shows no log line; the run's signatures are cached once
            # per run and classifier (run_sigs), which is all the red units below read.
            run_sigs(o_r, decided, name, now)
            continue
        lines, num, per_job = explain_run_jobs(o_r, decided, tail, repo)
        explained[name] = (lines, num)
        if not any("LOG UNREADABLE" in l for l in lines):
            save_run_sigs(o_r, decided, name, per_job)
    return explained


def run_report(o_r: str, run_id: Any, tail: int, repo: Optional[str], *, runs: CiRuns) -> str:
    """One run explained (`agentctl ci-why <run>`); a run GitHub does not know says so."""
    rid, said = run_target(o_r, run_id, runs=runs)
    try:
        lines, _ = explain_run(o_r, {"databaseId": int(rid)}, tail, repo)
    except RuntimeError as e:
        if "HTTP 404" not in str(e):
            raise
        lines = [f"  no such run: {str(e)[:200]}"]
    return f"run {o_r}#{rid}\n" + "".join(f"  {l}\n" for l in said) + "\n".join(lines)
