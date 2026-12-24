# agentctl, part `landrun`: a land run: the tool environment and the push's argv and bounds, and the process group watched for its stall and its hook
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import contextlib
import os
import re
import signal
import subprocess
import time
from typing import Any, Callable, TypedDict
from agentctl.procrunner import process_runner
from agentctl.queueknobs import knob_land_stall_min, knob_push_stall_secs, knob_push_wall_min
from agentctl.fixerknobs import knob_stall_cpu_seconds
from agentctl.core import HOME, SHORT, print_error, process_cache
from agentctl.procs import ps_rows
from agentctl.psparse import PsRow
from agentctl.paths import reds_dir
from agentctl.forgeapi import forge_env
from agentctl.landbeat import watch_lease_loss
from agentctl.ports import LeaseSet


def _descendants(rows: Any, leader: Any) -> Any:
    """The pids of process `leader` and every descendant of it, whatever group each runs in."""
    kids = {}
    for row in rows:
        kids.setdefault(row.ppid, []).append(row.pid)
    tree, todo = set(), [leader]
    while todo:
        cur = todo.pop()
        if cur not in tree:
            tree.add(cur)
            todo += kids.get(cur, [])
    return tree


def group_cpu_seconds(pgid: Any) -> Any:
    """The CPU seconds the step's work has used: every live process of process group `pgid` AND every descendant of its
    leader, whatever group it runs in (ps's cumulative TIME), or 0. ISSUE 20261108T232313-7384d0: the movies hook's
    run-script-tests runs each self-test in a process group of its own, so a push whose hook ran scripttests for 19
    silent minutes read "no output and no CPU" and was ended twice."""
    rows = ps_rows(("pid", "ppid", "pgid", "time", "stat"))
    tree = _descendants(rows, int(pgid))
    mine = [x for x in rows if x.pgid == int(pgid) or x.pid in tree]
    # A RUNNABLE PROCESS IS PROGRESS (as movies' stall-watch.sh counts it): under a load of 75 on 18 cores a busy child
    # is granted ~0.25 CPU-s a second, under the judge's 1 s a window, yet it is working, not stalled. Each sample with
    # one of the tree running or waiting for a CPU (state R) is credited STALL_CPU_SECONDS.
    # A process new since the last sample is no progress (a hook's helper loop forks one every second).
    seen = _tree_seen.get(pgid, set())
    if any(x.stat.startswith("R") and x.pid in seen for x in mine):
        _runnable_credit[pgid] = _runnable_credit.get(pgid, 0.0) + knob_stall_cpu_seconds()
    _tree_seen[pgid] = {x.pid for x in mine}
    # ps's d-hh:mm:ss: a day is 86400 s (the old split read it as 60 s)
    return sum(x.cpu_seconds for x in mine) + _runnable_credit.get(pgid, 0.0)


_runnable_credit, _tree_seen = process_cache({}), process_cache({})


def stall_clock():
    """The stall judge's clock (tests drive it, with group_cpu_seconds, so no verdict depends on the machine's load)."""
    return time.monotonic()  # wall: waits on and times real processes and threads


def run_watched(argv: list[str], cwd: str, env: dict[str, str] | None, log_path: str, step: str, stall: float | None = None, sampler: Callable[[], None] | None = None, cpu: Callable[[int], float] | None = None, clock: Callable[[], float] | None = None, wall: float | None = None,
                quiet_ok: bool = False, hook_stall: float | None = None, hooks: Callable[[int], bool] | None = None, *,
                leases: LeaseSet):
    """Run argv (its own process group, stdin closed), its output into a file beside log_path. (returncode, output);
    returncode None when it STALLED: no output and no CPU in its process group for `stall` seconds, after which the
    group is ended. Waits with Popen.wait, never a sleep. `cpu` (pgid -> CPU seconds) and `clock` are the samples the
    verdict reads: group_cpu_seconds and stall_clock unless given. quiet_ok: a step that legitimately waits quietly
    (a remote run polled without output) renews the leases this process holds (`leases`) at every poll, so its own `stall`
    bound ends it, not the leases' TTL. hook_stall (a push's): while a pre-push hook runs in the group (`hooks`, pgid
    -> bool: group_runs_hook unless given), it is judged as quiet_ok with hook_stall as its bound -- the hook bounds
    itself -- and `stall` judges the transport around it. A stalled run's output ends with its STALL_LINE (why)."""
    cpu_of, clock = cpu or group_cpu_seconds, clock or stall_clock
    hooks = hooks or group_runs_hook
    stall = stall if stall is not None else knob_land_stall_min() * 60
    out_path = f"{log_path}.{re.sub(r'[^A-Za-z0-9_-]', '_', step)}.out"
    with open(out_path, "w") as out:
        p = process_runner().popen(argv, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
    try:
        stalled = _watch_group(p, out_path, step, stall, sampler, cpu_of, clock, wall, quiet_ok,
                               hook_stall, hooks, leases=leases)
    except BaseException:  # a store error, a signal: never a child group left running, untracked
        _end_group(p)
        raise
    with open(out_path, errors="replace") as f:
        output = f.read()
    with contextlib.suppress(OSError):
        os.unlink(out_path)
    if stalled:
        output += f"{'' if not output or output.endswith(chr(10)) else chr(10)}{STALL_LINE}{stalled}\n"
    return (None if stalled else p.returncode), output


STALL_LINE = "agentctl: ended, "  # run_watched's last output line of a run it ended: STALL_LINE + why


def stall_reason(output: str | None):
    """Why run_watched ended a run (its output's STALL_LINE), or None."""
    for line in reversed((output or "").splitlines()):
        if line.startswith(STALL_LINE):
            return line[len(STALL_LINE):].strip()
    return None


HOOK_COMMAND = re.compile(r"(^|[\s/])hooks/pre-push(\s|$)")


def group_runs_hook(pgid: int) -> bool:
    """Whether a live process of group `pgid` is a git pre-push hook (`.../hooks/pre-push <remote> <url>`)."""
    return _hook_in_group(pgid, ps_rows(("pgid", "command")))


def _hook_in_group(pgid: int, rows: list[PsRow]) -> bool:
    return any(r.pgid == int(pgid) and HOOK_COMMAND.search(r.args) for r in rows)


def _group_gone_on(p: Any, sig: Any) -> Any:
    """Signal the step's group; True when the step is over already (no such group, or no leader left to signal)."""
    try:
        os.killpg(p.pid, sig)
    except ProcessLookupError:
        return True
    except PermissionError:
        if p.poll() is not None:
            return True
        try:
            p.send_signal(sig)
        except ProcessLookupError:
            return True
    return False


def _end_group(p: subprocess.Popen[Any]) -> None:
    """SIGTERM, then SIGKILL, the step's process group. macOS answers EPERM for a group whose members have all exited
    but are not reaped yet (2026-11-22: a quiet step ending as its watch ended it, at load 290): the step is over then;
    a live leader it refuses is signalled alone."""
    for sig, grace in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        if _group_gone_on(p, sig):
            return
        try:
            p.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue


class GroupProgress:
    """What a watched group last did: its output size and CPU, and when either last moved."""

    def __init__(self, started: Any) -> None:
        self.size, self.cpu, self.changed = -1, None, started

    def stalled(self, size: Any, cpu: Any, now: Any, need: Any, hook_toggled: Any, bound: Any) -> bool:
        """Progress: output grew, or the group used a real second of CPU since the last progress (the hook idle in `wait`
        with only its watchdog polling used ~0.08 s in 50 min, 2026-10-27: that is not progress); a hook ending is
        progress too (the transport's bound starts there). Else whether it has gone `bound` s without."""
        if size != self.size or self.cpu is None or cpu - self.cpu >= need or hook_toggled:
            self.size, self.cpu, self.changed = size, cpu, now
            return False
        return now - self.changed > bound


def poll_verdict(lease_why: Any, stalled: Any, bound: Any, in_hook: Any, waited: Any, wall: Any) -> Any:
    """The first reason to end the group at this poll: its lease lost, no progress within `bound`, past its wall bound."""
    if lease_why:
        return lease_why
    if stalled:
        return f"no output and no CPU for {bound:g} s" + (" while its pre-push hook ran" if in_hook else "")
    if wall is not None and waited > wall:  # busy or not: the wall bound (a push's)
        return f"past its wall bound of {wall:g} s"
    return None


def _exited_within(p: subprocess.Popen[Any], seconds: float) -> bool:
    """Whether the process exited within `seconds`."""
    try:
        p.wait(timeout=seconds)
        return True
    except subprocess.TimeoutExpired:
        return False


def _in_hook(hook_stall: float | None, hooks: Callable[[int], bool], pid: int):
    """Whether the group is in the pre-push hook (only judged when a hook bound is set)."""
    return hook_stall is not None and hooks(pid)


def _judged_end(p: subprocess.Popen[Any], why: str, step: str):
    """Ends the group on the verdict `why` (and returns it) -- unless it exited while it was judged (a late wakeup under
    load): its own end, None."""
    if p.poll() is not None:
        return None
    print_error(f"{why}: ending {step}")
    _end_group(p)
    return why


def _watch_group(p: subprocess.Popen[Any], out_path: str, step: str, stall: float, sampler: Callable[[], None] | None, cpu_of: Callable[[int], float], clock: Callable[[], float], wall: float | None, quiet_ok: bool = False, hook_stall: float | None = None, hooks: Callable[[int], bool] = group_runs_hook, *, leases: LeaseSet):
    """run_watched's wait: why it ended the group (it stalled, lost a lease, passed its wall bound), or None when the
    group exited by itself."""
    seen, polls, in_hook = GroupProgress(clock()), 0, False
    poll = max(0.2, min(15.0, stall / 4))
    need = knob_stall_cpu_seconds()
    t_start = clock()  # the wall bound reads the same clock: tests drive it, so no verdict depends on the load
    while not _exited_within(p, poll):
        if sampler:
            sampler()
        size, cpu = os.path.getsize(out_path), cpu_of(p.pid)
        was_hook, in_hook = in_hook, _in_hook(hook_stall, hooks, p.pid)
        polls += 1
        why = watch_lease_loss(step, size, cpu, polls, quiet_ok or in_hook, leases=leases)
        now = clock()
        bound = hook_stall if in_hook else stall
        stalled = seen.stalled(size, cpu, now, need, was_hook != in_hook, bound)
        why = poll_verdict(why, stalled, bound, in_hook, now - t_start, wall)
        if why:
            return _judged_end(p, why, step)
    return None


# ---------------------------------------------------------------- land / env
SDKMAN_BINS = [f"{HOME}/.sdkman/candidates/sbt/current/bin", f"{HOME}/.sdkman/candidates/java/current/bin"]


def tool_env():
    """os.environ with sdkman's sbt and java first on PATH (the movies hook's sbt check needs them) -- moved to the
    front when PATH already holds them further back (a fixer's environment: another java ahead of sdkman's)."""
    env = dict(os.environ)
    bins = [b for b in SDKMAN_BINS if os.path.isdir(b)]
    env["PATH"] = ":".join(bins + [p for p in env.get("PATH", "").split(":") if p not in bins])
    java_home = f"{HOME}/.sdkman/candidates/java/current"
    if not env.get("JAVA_HOME") and os.path.isdir(java_home):
        env["JAVA_HOME"] = java_home
    # the movies hook's known-red baseline: `<dir>/<main sha>`, written by baseline_failures (a hook without the mode
    # ignores it)
    env.setdefault("PREPUSH_BASELINE_DIR", reds_dir("baseline-out"))
    env["KINOWO_FORGE"] = "github"  # the movies hook's gate and tools read GitHub (scripts/forge-gh)
    try:  # as the lander App on ci-runner
        env = forge_env(SHORT["movies"], env, kind="token handoff")
    except (Exception, SystemExit) as e:
        print_error(f"tool env: no GitHub App token for movies ({str(e)[:120]}); the hook reads without one")
    return env


class PushBounds(TypedDict):
    stall: float
    wall: float
    hook_stall: float


def push_bounds() -> PushBounds:
    """A push's bounds: `stall` for its transport; while its pre-push hook runs, the hook's own -- the check outside the
    lock's (LAND_STALL_MIN), its leases renewed at every poll (run_watched hook_stall); `wall` over all of it."""
    return PushBounds(stall=knob_push_stall_secs(), wall=knob_push_wall_min() * 60,
                      hook_stall=knob_land_stall_min() * 60)


def push_argv(remote: str, src: str, dst: str = "main"):
    argv = ["git", "push", remote, f"{src}:refs/heads/{dst}"]
    assert not any(a in ("--no-verify", "-n", "--force", "-f") or a.startswith("--force") for a in argv)
    return argv
