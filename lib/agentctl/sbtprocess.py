# agentctl, part `sbtprocess`: the sbt server facts the stalled-command rule and the other agentctl modules read (CPU samples, sbt-warm marks), and the ending of a process
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
import os
import re
import signal
import subprocess
import time
from contextlib import suppress
from dataclasses import dataclass
from typing import Any
from agentctl.procrunner import process_runner
from agentctl.ids import stamp
from agentctl.timefmt import iso_at
from agentctl.govknobs import (
    knob_sbt_progress_cpu_per_min, knob_sbt_stall_min)
from agentctl.core import HOME, pid_alive
from agentctl.paths import state_root
from agentctl.clock import wall_sleep


# A RATE NEEDS A COMPARABLE SAMPLE: the laptop sleeps (1565 sleep/wakes since boot, pmset 2026-11-07), and wall time runs
# on while the JVM is frozen, so the first pass after a long sleep spread a busy server's few minutes of CPU over hours
# and read it as idle since before the sleep. A previous sample older than two 15-min passes (the pass not running), or
# from the future (another clock), says nothing about CPU: the server starts over.
SBT_SAMPLE_MAX_GAP_MIN = 30


# ...and a shorter sleep is no idle time either: 25 min asleep after a pass read a command's minute of CPU as no CPU for
# 26 min, over the 20-min stall limit. The samples are dated by the AWAKE clock (CLOCK_UPTIME_RAW: it stops while the
# laptop sleeps; Linux's CLOCK_MONOTONIC stops in suspend too), so a rate and an idle time count awake minutes only. A
# record from another clock (an older agentctl's wall time, a previous boot's) reads as from the future: it starts over.
SBT_SAMPLE_CLOCK = getattr(time, "CLOCK_UPTIME_RAW", time.CLOCK_MONOTONIC)


def awake_now():
    """Seconds of the awake clock the sbt reaper dates its CPU samples by (SBT_SAMPLE_CLOCK)."""
    return time.clock_gettime(SBT_SAMPLE_CLOCK)  # wall: waits on and times real processes and threads


def sbt_warm_state():
    return os.environ.get("KINOWO_SBT_WARM_STATE") or os.path.join(HOME, ".cache", "kinowo-sbt-warm")


def _read_serving(path: Any) -> Any:
    """(checkout root, the fields of its .serving mark) of one sbt-warm mark; None when it cannot be read or holds too few."""
    try:
        with open(path) as f:
            parts = f.read().split(None, 2)
        with open(path[: -len(".serving")] + ".root") as f:
            root = f.read().strip()
    except OSError:
        return None
    return (root, parts) if len(parts) >= 2 else None


def _serving_row(parts: Any) -> Any:
    owner = int(parts[1]) if parts[1].isdigit() else None  # `-`: no owner
    return int(parts[0]) if parts[0].isdigit() else 0, owner, parts[2].strip() if len(parts) > 2 else ""


def sbt_serving() -> dict[str, tuple[int, int | None, str]]:
    """{checkout root: (serving sbt-warm pid, owner pid or None, command)} from sbt-warm's .serving marks."""
    seen = [_read_serving(path) for path in glob.glob(os.path.join(sbt_warm_state(), "*.serving"))]
    return {root: _serving_row(mark) for root, mark in filter(None, seen)}


def tree_cpu(pid: int, procs_cpu: dict[int, float], children: dict[int, list[int]]) -> float:
    """CPU seconds of pid and every descendant (the server and its forked test JVMs)."""
    total, todo = 0.0, [pid]
    while todo:
        p = todo.pop()
        total += procs_cpu.get(p, 0.0)
        todo += children.get(p, [])
    return total


def comparable(rec: dict[str, Any], now: float) -> bool:
    """Whether the previous sample can be judged against: taken before now and at most SBT_SAMPLE_MAX_GAP_MIN ago. A
    record from before 'at' existed is dated by 'since'."""
    return bool(0 <= now - rec.get("at", rec["since"]) <= SBT_SAMPLE_MAX_GAP_MIN * 60)


def working(rec: dict[str, Any], cpu: float, now: float, progress_cpu_per_min: float) -> bool:
    """Whether the server used CPU since the previous pass faster than an idle JVM does (or its pid was reused: less CPU
    than before)."""
    if cpu < rec.get("cpu", -1):
        return True
    minutes = max((now - rec.get("at", rec["since"])) / 60, 1 / 60)
    return bool((cpu - rec["cpu"]) / minutes > progress_cpu_per_min)


def idle_minutes(rec: dict[str, Any], cpu: float, now: float, progress_cpu_per_min: float) -> float | None:
    """The minutes the server has been without progress since its record's `since`, or None when it starts over: no
    record, none comparable (comparable), or it worked since the previous pass (working)."""
    if not rec or not comparable(rec, now) or working(rec, cpu, now, progress_cpu_per_min):
        return None
    return (now - rec["since"]) / 60


def _ended_serving(serve: tuple[int, int | None, str]) -> list[str]:
    """The reason the serving command (sbt-warm pid, owner pid, command) is orphaned -- its sbt-warm or owner ended."""
    spid, owner, _cmd = serve
    return serving_ended(serve, pid_alive(spid), pid_alive(owner) if owner else True)


def serving_ended(serve: tuple[int, int | None, str], warm_alive: bool, owner_alive: bool) -> list[str]:
    """_ended_serving over what was read: whether the serving sbt-warm and the owner (True when there is none) are alive."""
    spid, owner, cmd = serve
    if warm_alive and owner_alive:
        return []
    return [f"serving `{cmd[:60]}` for {'sbt-warm pid ' + str(spid) if not warm_alive else 'owner pid ' + str(owner)}, which ended"]


@dataclass(frozen=True)
class SbtLimits:
    """The stalled-command rule's tunables, read once per pass of one server (sbt_limits): the minutes a command may run
    with no CPU (stall) and the CPU seconds a minute that count as progress. An idle detached server is pruner's."""
    stall_min: float
    progress_cpu_per_min: float


def sbt_limits() -> SbtLimits:
    return SbtLimits(knob_sbt_stall_min(), knob_sbt_progress_cpu_per_min())


def _stalled_command(mins: float, cwd: str, clients: dict[str, Any], limits: SbtLimits) -> list[str]:
    """A command running (an sbtn client in the checkout) and no CPU for SBT_STALL_MIN: stalled."""
    if clients.get(cwd) and mins >= limits.stall_min:
        return [f"a command running (sbtn pid {clients[cwd][0]}) and no CPU for {int(mins)} min"]
    return []


def sbt_stuck_reasons(pid: int, cwd: str, cpu: float, clients: dict[str, Any], serving: dict[str, Any],
                      state: dict[str, Any], now: float) -> list[str]:
    """Why the sbt server pid (checkout cwd, tree CPU seconds) is stuck: an orphaned serving command, or a running
    command and no CPU for SBT_STALL_MIN ("no CPU" is under SBT_PROGRESS_CPU_PER_MIN since the previous pass, judged
    only against a comparable sample, SBT_SAMPLE_MAX_GAP_MIN). Updates state[pid] = {cpu, at (that sample), since (idle
    from)}. A detached idle server with no client is pruner's (its idle-sbt-servers rule)."""
    limits = sbt_limits()
    serve = serving.get(cwd)
    reasons = _ended_serving(serve) if serve else []
    rec = state.get(str(pid)) or {}
    idle_min = idle_minutes(rec, cpu, now, limits.progress_cpu_per_min)
    if idle_min is None:
        state[str(pid)] = {"cpu": cpu, "at": now, "since": now}
        return reasons
    rec.update(cpu=cpu, at=now)
    return reasons + _stalled_command(idle_min, cwd, clients, limits)


def thread_dump(pid: int, cwd: str, now: float) -> str:
    d = state_root("sbt-dumps")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{pid}-{stamp('file', now)}.txt")
    try:
        r = process_runner().run(["jcmd", str(pid), "Thread.print"], capture_output=True, text=True, timeout=60)
        with open(path, "w") as f:
            f.write(f"# sbt server pid {pid}, checkout {cwd}\n{r.stdout}{r.stderr}")
        return path
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"(no thread dump: {e})"


def is_sbt(cmd: str) -> bool:
    return bool(("java" in cmd.split(" ", 1)[0] and re.search(r"xsbt\.boot|sbt-launch|sbt\.boot|\bsbt\.server", cmd))
                or re.search(r"scripts/sbt-warm --keep", cmd))


REAP_LOG = None  # a test's override; else reap_log_path(): under the state root, resolved at each use


def reap_log_path() -> str:
    return REAP_LOG or state_root("reap.log")


def reap_log(line: str, now: float) -> None:
    os.makedirs(os.path.dirname(reap_log_path()), exist_ok=True)
    with open(reap_log_path(), "a") as f:
        f.write(f"{iso_at(now)} {line}\n")


AGENT_WORK = re.compile(r"(^|/)claude( |$)|agentctl (land|waiting run|red fixer)\b|scripts/hooks/pre-push|scripts/sbt-warm")


def jvm_knob(name: str, default: Any) -> Any:
    """A tunable of the process-ending primitive, by its environment name."""
    return os.environ.get(name, default)


def end_process(pid: int, grace: float) -> str | None:
    """SIGTERM, SIGKILL after `grace` s: how it ended ("SIGTERM, 2s" / "SIGKILL after 10s"), None if it was gone. THE
    ending of a reaped process (maint's orphans and the JVM scan's alike: review 2026-11-26, maint sent SIGTERM only
    and logged a kill a TERM-ignoring JVM survived)."""
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return None
    waited = 0.0
    while waited < grace and pid_alive(pid):
        wall_sleep(0.5)  # wall: waits on and times real processes and threads
        waited += 0.5
    if not pid_alive(pid):
        return f"SIGTERM, {waited:.0f}s"
    with suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)
    return f"SIGKILL after {grace:.0f}s"


def term_grace() -> float:
    return float(jvm_knob("TERM_GRACE_SECONDS", 10))
