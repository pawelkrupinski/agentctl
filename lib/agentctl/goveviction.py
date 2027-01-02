# agentctl, part `goveviction`: idle kept servers (any project's; movies' sbt servers) the governor may evict, and the eviction of the one unused longest
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.machine import MachineProbe
from agentctl.ports import TimeSource
from agentctl.core import attempt, pid_alive
from agentctl.clock import wall_epoch
from agentctl.filelock import lock_held
from agentctl.filelog import note_event
from agentctl.govtickets import gov_log
from agentctl.keeperregistry import StopCommand, held_busy, keeper_root_files, run_stop, stop_command


GOV_EVICT_IDLE = 60     # a kept server unused this long (seconds) may be evicted


def evictable_root(root_file: str, prefix: str) -> str | None:
    """The checkout of the kept server whose files start with `prefix`, when it is one the governor may evict: a live
    server in a non-root-checkout directory, neither serving nor in a call."""
    try:
        with open(root_file) as rf, open(prefix + ".pid") as pf:
            root, pid = rf.read().strip(), int(pf.read().strip())
    except (OSError, ValueError):
        return None
    if not os.path.isdir(root) or os.path.isdir(os.path.join(root, ".git")) or not pid_alive(pid):
        return None
    return None if os.path.exists(prefix + ".serving") or lock_held(prefix + ".busy") else root


def idle_servers(min_idle: float | None = None) -> list[tuple[float, str, str]]:
    """The kept servers the governor may evict, unused longest first: [(idle seconds, root, key prefix)]. Never the
    root checkout's (the owner's own), a serving one, or one a call is running in (its busy lock held)."""
    min_idle = GOV_EVICT_IDLE if min_idle is None else min_idle
    out = []
    for f in keeper_root_files():
        prefix = f[:-5]
        root = evictable_root(f, prefix)
        idle = attempt(lambda: wall_epoch() - os.path.getmtime(prefix + ".used"), None, catch=(OSError,)) if root else None
        if idle is not None and idle >= min_idle:
            out.append((idle, root, prefix))
    return sorted(out, reverse=True)


def _evict_locked(stop: StopCommand, idle: float, root: str, why: str, now_: float) -> bool:
    """Stop this kept server (its busy lock held). True when it stopped."""
    failed = run_stop(stop, root)
    if failed:  # review 2026-11-26: a failed stop freed nothing, so it is no eviction
        gov_log(f"evict {root}: {failed}", now_)
        return False
    gov_log(f"evicted the idle {stop.server} of {root} (unused {int(idle // 60)} min) for: {why}", now_)
    note_event("sbt-server", root, "idle", "evicted", "governor", at=now_, detail=why)
    return True


def _evict_one(idle: float, root: str, prefix: str, why: str, now_: float) -> bool:
    with held_busy(prefix) as held:  # not held: a call started meanwhile
        return held and _evict_locked(stop_command(root, prefix), idle, root, why, now_)


def gov_evict(why: str, now_: float) -> str | None:
    """Stop the idle kept server unused longest. The evicted checkout, or None."""
    return next((root for idle, root, prefix in idle_servers() if _evict_one(idle, root, prefix, why, now_)), None)


def gov_evict_cmd(a: Any, machine: MachineProbe, *, clock: TimeSource) -> int:
    if a.dry_run:
        for idle, root, _p in idle_servers():
            print(f"would evict {root} (unused {int(idle // 60)} min)")
        return 0
    root = gov_evict("by hand (agentctl gov evict)", clock.time())
    print(f"evicted {root}" if root else "no idle sbt server to evict")
    return 0
