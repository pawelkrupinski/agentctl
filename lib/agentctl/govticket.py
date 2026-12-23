# agentctl, part `govticket`: an admitted ticket: the exclusive lock the work holds, its record beside it, its admission written, its release
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import fcntl
import json
import os
from typing import IO, Any
from agentctl.clock import wall_epoch
from agentctl.timefmt import iso_at
from agentctl.statefile import write_json, note_failure, unlink_file
from agentctl.filelog import file_event, note_events
from agentctl.causes import governor_cause
from agentctl.govtickets import gov_bump, gov_log_end


class GovTicket:
    def __init__(self, path: str, rec: dict[str, Any], f: IO[str] | None = None) -> None:
        self.path, self.rec, self.f = path, rec, f
        self.waited, self.why = rec.get("waited", 0.0), rec.get("waited_on")

    def release(self):
        if self.f is None and not os.path.exists(self.path):
            return
        for p in (self.path[:-5] + ".json", self.path):
            unlink_file(p)
        try:
            gov_log_end(os.path.basename(self.path))
        except OSError as e:
            note_failure("governor log end not written", e)
        if self.f:
            self.f.close()
            self.f = None
        gov_bump()


def gov_take_ticket(d: Any, t0: Any, ticket: Any, fd: Any) -> Any:
    """(ticket path, the open lock file or None): the admitted work's exclusive lock, on the inherited `fd` or a file."""
    path = ticket or os.path.join(d, f"t-{t0:.6f}-{os.getpid()}.lock")
    if fd is not None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return path, None
    f = open(path, "a+")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return path, f


def gov_admit_write(d: Any, path: Any, rec: Any) -> Any:
    """The admission's record beside its ticket, one line of the admits log, and its wait and admission as events
    (filelog.py: the ticket opened `waiting` when it asked, `admitted` now; why it waited the wait's cause)."""
    write_json(path[:-5] + ".json", rec)
    what = f"{rec['class']} {rec.get('job') or rec.get('kind')} ({rec.get('label')}, {rec['cores']:g} cores)"
    note_events([file_event("gov-ticket", rec["id"], None, "waiting", governor_cause(rec.get("waited_on")),
                            at=rec["at"] - rec["waited"], detail=rec.get("waited_on"), text=what, key="opened"),
                 file_event("gov-ticket", rec["id"], "waiting", "admitted", "governor", at=rec["at"], text=what,
                            key="admitted")])
    with open(os.path.join(d, "admits.jsonl"), "a") as af:
        af.write(json.dumps({k: rec[k] for k in ("class", "mem", "cores", "job", "label", "kind", "at", "waited",
                                                 "waited_on", "id")}) + "\n")


def ticket_record(path: str, cls: str, mem: float, cores: float, job: Any, label: str, kind: str, pid: Any, cwd: Any,
                  waited: float, waited_on: Any) -> dict[str, Any]:
    """The admitted work's record: what it was charged, who holds it, where, since when and what it waited on."""
    at = wall_epoch()
    return {"class": cls, "mem": mem, "cores": cores, "job": job, "label": label, "kind": kind,
            "pid": pid, "cwd": cwd, "at": at, "since": iso_at(at), "waited": waited,
            "waited_on": waited_on, "id": os.path.basename(path)}
