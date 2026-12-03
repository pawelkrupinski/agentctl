# agentctl, part `checkevents`: THE CHECK EVENTS' SINK -- each check record as one structured line for VictoriaLogs (the fleet's log store), behind a port, with a fake
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# The owner (2026-12-03): "EVENTS go to VictoriaLogs: one structured JSON line per check run, refusal, follow-up
# classification". The local check log (checklog.py) is the write buffer: a record is appended there first, and shipped
# through stats.py's own ingest (the pass that already ships the pipeline's records, `source:agentctl`), with its original
# `_time`, so a backfill keeps its dates. A sink that fails leaves the record in the log for the next sync.

from typing import Any, Callable, Iterable, Protocol
from agentctl.checkrecord import CheckRec
from agentctl.timefmt import iso_at


class CheckEventSink(Protocol):
    def emit(self, records: Iterable[CheckRec]) -> int: ...


class NoCheckEvents:
    """No store to ship to (a host with no stats URL): nothing is sent."""

    def emit(self, records: Iterable[CheckRec]) -> int:
        return 0


class InMemoryCheckEvents:
    """The fake: the lines a sink would have posted."""

    def __init__(self) -> None:
        self.lines: list[dict[str, Any]] = []

    def emit(self, records: Iterable[CheckRec]) -> int:
        new = [check_event(r) for r in records]
        self.lines += new
        return len(new)


class VictoriaCheckEvents:
    """The leaf over stats.py's `stats_post(url, records)`."""

    def __init__(self, url: str, post: Callable[[str, list[dict[str, Any]]], Any]) -> None:
        self.url, self.post = url, post

    def emit(self, records: Iterable[CheckRec]) -> int:
        lines = [check_event(r) for r in records]
        if lines:
            self.post(self.url, lines)
        return len(lines)


def check_event(r: CheckRec) -> dict[str, Any]:
    """A record as a VictoriaLogs line: `record: agentctl.check` (or agentctl.check_followup), its time the record's own end."""
    at = float(r.get("end") or r.get("start") or 0)
    kind = "agentctl.check_followup" if r.get("source") == "followup" else "agentctl.check"
    return {**{k: v for k, v in r.items() if v is not None}, "record": kind, "source_of": r.get("source"), "source": "agentctl",
            "_time": iso_at(at), "_msg": f"{kind} {r.get('workflow')}/{r.get('check')} {r.get('id')}: {r.get('outcome')}"}
