# agentctl, part `runnerwait`: a remote check's job queued for a runner far longer than a queue explains is a condition, not silent hours (runner_waiting_jobs, probe_check_runner_wait, runner_wait_alert)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Callable
from agentctl.timefmt import iso_epoch
from agentctl.agewords import fmt_age
from agentctl.forgeapi import api
from agentctl.conditions import open_condition, run_probe
from agentctl.ports import InboxSink

# THE RUNNER WAIT (2026-12-03: movies' landing-check run 47102041003, its `check (rest)` job queued 1.5 h, GitHub listing the run
# but ci-runner's runner scheduler running a pin from before its listing fixes: nothing said so, and the batch it held waited
# with four more behind it). A check job normally gets its runner in minutes (the busiest 2026-11 waits ~20 min); past this
# nothing in the queue explains it, whatever the scheduler thinks it sees.
REMOTE_RUNNER_WAIT = 30 * 60  # s a check job (not the plan) may be queued before a STALLED condition says so


def runner_waiting_jobs(jobs: Any, now: float) -> list[str]:
    """Names of the jobs (a jobs summary or the API's: name, status, created_at) but the plan's queued REMOTE_RUNNER_WAIT or more."""
    return [j.get("name") or "?" for j in jobs or []
            if j.get("name") != "plan" and j.get("status") == "queued"
            and now - (iso_epoch(j.get("created_at")) or now) >= REMOTE_RUNNER_WAIT]


def probe_check_runner_wait(a: dict[str, Any], now: Callable[[], float]) -> tuple[bool | None, str]:
    """No job of run a['run'] waits for a runner past the bound any more (a runner took it, or the run ended); `now` the clock."""
    jobs = (api(a["o_r"], "GET", f"actions/runs/{a['run']}/jobs", {"per_page": 100}) or {}).get("jobs") or []
    waiting = runner_waiting_jobs(jobs, now())
    return not waiting, f"run {a['run']}: " + (f"{', '.join(waiting)} still queued for a runner" if waiting else "no job waits for a runner")


class RunnerWaitAlert:
    """A remote-check poll's notice (checkpoll.remote_check_polled): runner_wait_alert with its store and inbox, a stable
    repr (the golden recordings of a fake remote_check hold its arguments)."""

    def __init__(self, store: Any, inbox: InboxSink) -> None:
        self.store, self.inbox = store, inbox

    def __call__(self, o_r: str, rem: dict[str, Any], now: float) -> None:
        runner_wait_alert(o_r, rem, now, store=self.store, inbox=self.inbox)

    def __repr__(self) -> str:
        return "RunnerWaitAlert"


def runner_wait_alert(o_r: str, rem: dict[str, Any], now: float, *, store: Any, inbox: InboxSink) -> None:
    """Open the STALLED condition of a remote check whose job waits for a runner past the bound (one per run, cleared when
    a runner takes the job; the escalation and inbox machinery of every condition carries it)."""
    waiting = runner_waiting_jobs(rem.get("jobs"), now)
    if not waiting or rem.get("run") is None:
        return
    text = (f"STALLED: remote check run {rem['run']} ({rem.get('branch')}): {', '.join(waiting)} queued for a runner over "
            f"{fmt_age(REMOTE_RUNNER_WAIT)}. A queue does not explain it: ci-runner's movies-runner-scheduler may not see the "
            f"job (a stale pin of scripts/ci/runner_scheduling, its journal never naming the run) or has no room")
    probe = run_probe(partial(probe_check_runner_wait, now=lambda: now), {"o_r": o_r, "run": rem["run"]})
    open_condition("STALLED", text, probe, [], key=f"check-runner-wait-{rem['run']}", command="land", grace=0, store=store, inbox=inbox)
