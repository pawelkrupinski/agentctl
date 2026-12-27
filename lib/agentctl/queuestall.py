# agentctl, part `queuestall`: the queue's dead-man switch -- open changes and no change moving names its blocker
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE 41-HOUR STALL (2026-11-23 07:45 to 11-25 02:11, the transition analysis' sink 1): no change moved at all while 4+
# changes sat 14-19 h "queued ... held" behind Main #2877, and no condition named it (`waiting-rounds` opened and closed
# 25 times in 28 days, never for this). Now the server's tick looks every round: changes are open and NO change item
# moved (entered a state: a reminder does not count) for knobs.QUEUE_STALL_AFTER s (60 min: the owner, 2026-11-26) ($AGENTCTL_QUEUE_STALL_AFTER) opens ONE condition, `QUEUE STALLED`,
# whose text names the head blocker -- the oldest open change, its state and age, what holds it, and the open gate red
# -- so the owner is asked once and the stall's time is attributable. Its probe (queue_moving) closes it when a change
# moves again or none is open. An alert, never a hold: it blocks nothing.

from functools import partial
from typing import Any, Callable, Optional

from agentctl.answer import Answer
from agentctl.statemachines import machine_state, open_items
from agentctl.itemfind import open_or_recent
from agentctl.queueknobs import QUEUE_STALL_AFTER, knob_queue_stall_after
from agentctl.conditions import open_condition, run_probe
from agentctl.agewords import fmt_age
from agentctl.forgeapi import api
from agentctl.timefmt import iso_epoch
from agentctl.ports import InboxSink

def _open_changes(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in changes if not machine_state("change", c["state"]).terminal]


def head_blocker(changes: list[dict[str, Any]], reds: list[dict[str, Any]], now: float) -> str:
    """The blocker at the head of the queue, in words: the oldest open change (its state, age, hold) and the gate red."""
    oldest = min(_open_changes(changes), key=lambda c: float(c.get("entered_at", now)))
    return (f"{oldest['id']} {oldest['state']} for {fmt_age(now - float(oldest.get('entered_at', now)))}"
            f"{_held_words(oldest)}{_gate_words(reds)}")


def _held_words(change: dict[str, Any]) -> str:
    hold = (change.get("data") or {}).get("hold") or {}
    if not hold:
        return ""
    return f", held: {hold.get('why')}" + (f" (by {hold['blocker']})" if hold.get("blocker") else "")


def _gate_words(reds: list[dict[str, Any]]) -> str:
    gate = [r for r in reds if (r.get("data") or {}).get("gate") and not machine_state("red", r["state"]).terminal]
    return "; the gate is red: " + ", ".join(_red_words(r) for r in gate[:3]) if gate else ""


def _red_words(r: dict[str, Any]) -> str:
    d = r.get("data") or {}
    return f"{d.get('workflow') or '?'} #{(d.get('last_run') or {}).get('number')} ({r['id']}, {r['state']})"


def queue_stall(changes: list[dict[str, Any]], reds: list[dict[str, Any]], now: float,
                after: float = QUEUE_STALL_AFTER) -> Optional[str]:
    """The stall's text when changes are open and none moved for `after` s, else None."""
    if not _open_changes(changes):
        return None
    last = max(float(c.get("entered_at") or 0) for c in changes)
    if now - last < after:
        return None
    return (f"QUEUE STALLED: {len(_open_changes(changes))} change(s) open and none moved for {fmt_age(now - last)}; "
            f"the head blocker: {head_blocker(changes, reds, now)}")


def probe_queue_moving(_a: dict[str, Any], store: Any, now: Callable[[], float]) -> tuple[bool, str]:
    """The queue is moving: no change is open, or one moved within the bound (now: the tick's clock)."""
    t, after = now(), knob_queue_stall_after()
    stall = queue_stall(open_or_recent(store, "change", t - after), open_items(store, "red"), t, after)  # the open ones and any that moved within `after`: all queue_stall reads
    return stall is None, stall or "a change moved (or none is open)"


def queue_stall_step(store: Any, now: Callable[[], float], *, inbox: InboxSink) -> list[str]:
    """The tick's look: the condition opened (or refreshed) while the queue is stalled; its line, if any. An alert
    only: it holds and rejects nothing."""
    # policy: queue-stall
    probe = run_probe(partial(probe_queue_moving, store=store, now=now), {})
    if probe.ok is not Answer.NO:
        return []
    open_condition("STALLED", probe.detail, probe, [], key="queue-stall", command="land", store=store, inbox=inbox)
    return [probe.detail]


# THE RUNNER WAIT (2026-12-03: movies' landing-check run 47102041003, its `check (rest)` job queued 1.5 h, GitHub listing the run
# but ci-runner's runner scheduler running a pin from before its listing fixes: nothing said so, and the batch it held waited
# with four more behind it). A check job normally gets its runner in minutes (the busiest 2026-11 waits ~20 min). THE WAIT COUNTS
# FROM THE RUN'S LAST SERVED CHECK JOB (2026-12-27, run 52065280040: 7 checks queued for ci-runner's cores, two of its three jobs
# taken after 32 min, and the third's condition sent a fixer): a runner taking one shows the scheduler sees the run and its
# queue moves; none for the whole bound is a stall, or a queue so slow it is worth the same look.
REMOTE_RUNNER_WAIT = 30 * 60  # s a run's queued check job (not the plan) may go with no runner taking any of them before a STALLED condition says so


def _last_served(checks: list[dict[str, Any]]) -> float:
    """When a runner last took one of the check jobs, 0 for none yet (GitHub gives a queued job a started_at too: its creation)."""
    return max((iso_epoch(j.get("started_at")) or 0 for j in checks if j.get("status") != "queued"), default=0)


def runner_waiting_jobs(jobs: Any, now: float) -> list[str]:
    """Names of the jobs (a jobs summary or the API's: name, status, created_at, started_at) but the plan's queued
    REMOTE_RUNNER_WAIT or more, with no runner taking a job of the run in that time."""
    checks = [j for j in jobs or [] if j.get("name") != "plan"]
    served = _last_served(checks)
    return [j.get("name") or "?" for j in checks
            if j.get("status") == "queued"
            and now - max(iso_epoch(j.get("created_at")) or now, served) >= REMOTE_RUNNER_WAIT]


def probe_check_runner_wait(a: dict[str, Any], now: Callable[[], float]) -> tuple[bool, str]:
    """No job of run a['run'] waits for a runner past the bound any more (a runner took it, or the run ended); `now` the clock."""
    reply = api(a["o_r"], "GET", f"actions/runs/{a['run']}/jobs", {"per_page": 100})
    return _runner_wait_verdict(a["run"], runner_waiting_jobs(_jobs_of(reply), now()))


def _jobs_of(reply: dict[str, Any] | None) -> list[dict[str, Any]]:
    return (reply or {}).get("jobs") or []


def _runner_wait_verdict(run: int | str, waiting: list[str]) -> tuple[bool, str]:
    """(nothing waits, the line saying which jobs still wait for a runner)."""
    return not waiting, f"run {run}: " + (f"{', '.join(waiting)} still queued for a runner" if waiting else "no job waits for a runner")
