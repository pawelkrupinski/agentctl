# agentctl, part `govwaiters`: the governor's waiters: each unit of work waiting its turn has a file of its own; the live ones in admission order
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.core import pid_alive
from agentctl.clock import wall_epoch
from agentctl.statefile import read_record, write_json, unlink_file, mtime
from agentctl.procs import process_alive, process_start
from agentctl.govtickets import gov_bump, gov_dir
from agentctl.govclass import GOV_CLASSES
from agentctl.textfiles import glob_paths


GOV_UNREADABLE_MAX = 300.0  # s an unreadable waiter file is given (another process may be rewriting it) before it goes
GOV_ALIVE_TTL = 60.0    # s a waiter's start time, once read, vouches for its pid


def waiter_process_alive(pid: int, start: Any) -> bool:
    """The waiter's process runs: a start time that differs means a reused pid, unless ps gave none (a blip: a mismatch
    it cannot be sure of is not a reused pid)."""
    return (bool(start) and not process_start(pid)) or process_alive(pid, start)


def unreadable_for_now(path: str) -> bool:
    """A record that reads as nothing and is younger than GOV_UNREADABLE_MAX: torn or being rewritten, not yet gone."""
    return wall_epoch() - mtime(path) < GOV_UNREADABLE_MAX


def gov_waiter_present(path: str, cls: str, mem: float, cores: float, job: Any, label: str, kind: str, at: float) -> bool:
    """The waiter's own file is there; if it is gone, it is written again with its original `at` (False: it was gone)."""
    if mtime(path) > 0:  # mtime reads 0 for a file that is not there
        return True
    write_waiter(path, cls, mem, cores, job, label, kind, at)
    return False


def gov_waiter_alive(rec: dict[str, Any], alive_at: dict[tuple[int, str], float]) -> bool:
    """The waiter's process is alive (alive_at: (pid, start) -> when it was last seen so, the caller's memo for GOV_ALIVE_TTL)."""
    pid, start = int(rec.get("pid", 0) or 0), rec.get("start")
    if not pid or not pid_alive(pid):
        return False
    k = (pid, str(start))
    at = alive_at.get(k)
    if at is not None and wall_epoch() - at < GOV_ALIVE_TTL:
        return True
    ok = waiter_process_alive(pid, start)
    if ok:
        alive_at[k] = wall_epoch()
    return ok


def live_waiter(path: str, alive_at: dict[tuple[int, str], float]) -> Any:
    """The waiter's record when it is alive; None for one to skip (unreadable for now: never deleted on a blip) or
    that went (a dead or reused pid, an old unreadable file: its file is unlinked)."""
    rec = read_record(path)
    if not rec and unreadable_for_now(path):
        return None
    if rec and gov_waiter_alive(rec, alive_at):
        rec["path"] = path
        return rec
    if unlink_file(path):
        gov_bump()
    return None


def gov_waiters(alive_at: dict[tuple[int, str], float]) -> list[Any]:
    """The live waiters, in admission order: (class priority, arrival); alive_at: the caller's liveness memo (gov_waiter_alive)."""
    out = [rec for path in glob_paths(os.path.join(gov_dir(), "w-*.json")) if (rec := live_waiter(path, alive_at))]
    return sorted(out, key=lambda r: (GOV_CLASSES.get(r.get("class"), 9), r.get("at", 0)))


def gov_waiter_done(waiter_file: Any) -> Any:
    """The waiter's file goes; the next waiter is the head now: it looks at once."""
    unlink_file(waiter_file)
    gov_bump()


def write_waiter(path: str, cls: str, mem: float, cores: float, job: Any, label: str, kind: str, at: float) -> None:
    """The waiter's file: what the work asks for, its pid and when it started asking."""
    write_json(path, {"class": cls, "mem": mem, "cores": cores, "job": job, "label": label, "kind": kind,
                      "pid": os.getpid(), "at": at, "start": process_start(os.getpid())})
