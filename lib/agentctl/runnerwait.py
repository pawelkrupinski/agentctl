# agentctl, part `runnerwait`: a remote check's job queued for a runner far longer than a queue explains is a condition, not silent hours (RunnerWaitAlert, runner_wait_alert; the jobs and probe live in queuestall)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.agewords import fmt_age
from agentctl.conditions import open_condition, run_probe
from agentctl.queuestall import REMOTE_RUNNER_WAIT, probe_check_runner_wait, runner_waiting_jobs
from agentctl.ports import InboxSink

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
            f"{fmt_age(REMOTE_RUNNER_WAIT)}, no runner taking any of the run's checks in that time: ci-runner's "
            f"movies-runner-scheduler may not see the job (a stale pin of scripts/ci/runner_scheduling, its journal never "
            f"naming the run) or has no room (its journal's `STARVED check` line says what holds it)")
    probe = run_probe(partial(probe_check_runner_wait, now=lambda: now), {"o_r": o_r, "run": rem["run"]})
    open_condition("STALLED", text, probe, [], key=f"check-runner-wait-{rem['run']}", command="land", grace=0, store=store, inbox=inbox)
