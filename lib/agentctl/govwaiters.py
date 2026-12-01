# agentctl, part `govwaiters`: the governor's waiters: each unit of work waiting its turn has a file of its own; the live ones in admission order
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
import os
from typing import Any
from agentctl.core import pid_alive, process_cache
from agentctl.clock import wall_epoch
from agentctl.statefile import read_record, write_json, unlink_file, mtime
from agentctl.procs import process_alive, process_start
from agentctl.govtickets import gov_bump, gov_dir
from agentctl.govclass import GOV_CLASSES


GOV_UNREADABLE_MAX = 300.0  # s an unreadable waiter file is given (another process may be rewriting it) before it goes
GOV_ALIVE_TTL = 60.0    # s a waiter's start time, once read, vouches for its pid
_gov_alive = process_cache({})


def gov_waiter_alive(rec):
    pid, start = int(rec.get("pid", 0) or 0), rec.get("start")
    if not pid or not pid_alive(pid):
        return False
    k = (pid, str(start))
    at = _gov_alive.get(k)
    if at is not None and wall_epoch() - at < GOV_ALIVE_TTL:
        return True
    if start and not process_start(pid):
        return True  # ps gave no start time (a blip): a mismatch it cannot be sure of is not a reused pid
    ok = process_alive(pid, start)  # a reused pid is not the waiter
    if ok:
        _gov_alive[k] = wall_epoch()
    return ok


def gov_waiters():
    """The live waiters, in admission order: (class priority, arrival)."""
    out = []
    for p in glob.glob(os.path.join(gov_dir(), "w-*.json")):
        rec = read_record(p)
        if not rec and wall_epoch() - mtime(p) < GOV_UNREADABLE_MAX:
            continue  # unreadable now (torn, or being rewritten): skip this poll, never delete a live waiter's file
        if not rec or not gov_waiter_alive(rec):
            if unlink_file(p):
                gov_bump()
            continue
        rec["path"] = p
        out.append(rec)
    return sorted(out, key=lambda r: (GOV_CLASSES.get(r.get("class"), 9), r.get("at", 0)))


def gov_waiter_done(waiter_file: Any) -> Any:
    """The waiter's file goes; the next waiter is the head now: it looks at once."""
    unlink_file(waiter_file)
    gov_bump()


def write_waiter(path: str, cls: str, mem: float, cores: float, job: Any, label: str, kind: str, at: float) -> None:
    """The waiter's file: what the work asks for, its pid and when it started asking."""
    write_json(path, {"class": cls, "mem": mem, "cores": cores, "job": job, "label": label, "kind": kind,
                      "pid": os.getpid(), "at": at, "start": process_start(os.getpid())})
