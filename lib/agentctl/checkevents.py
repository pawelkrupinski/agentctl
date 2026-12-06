# agentctl, part `checkevents`: THE EVENTS' SHIPPER -- each check record, follow-up, drift red (and queue event) as one structured line for VictoriaLogs, behind a port with a fake, shipped once and replayed from the local log when the store is out of reach
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# The owner (2026-12-03): "EVENTS go to VictoriaLogs: one JSON line per check run, refusal, follow-up classification",
# "keep in grafana or victoria logs, whichever makes more sense ... locally acceptable but online is better". THE STORE is
# the fleet's own VictoriaLogs on monitoring-1 (the one every host's vector ships to, Grafana's `victorialogs` datasource);
# the laptop has no route to it but ssh, so reads go through the shared ssh master (checkvlssh.py, ONLY while one is up: a
# fresh ssh is a Touch ID prompt) and, since 2026-12-04, WRITES go over HTTPS with a bearer token (checkvlhttp.py: no master). THE LOCAL LOG IS THE WRITE BUFFER: a record is appended there first; an
# event is shipped when the store is reachable and its key is then noted in the shipped-keys file, so a store that was out
# of reach costs a delay, and a replay after losing the note is made idempotent by asking the store which keys it holds.

from typing import Any, Iterable, Optional, Protocol
from agentctl.checkcoverage import covered_by, coverage_key
from agentctl.checkfollowup import change_slug
from agentctl.checkrecord import CheckRec
from agentctl.shiplag import ShipLag, lag_state
from agentctl.statefile import note_failure
from agentctl.timefmt import iso_at

EVENT_CHECK, EVENT_FOLLOWUP, EVENT_DRIFT = "agentctl.check", "agentctl.check_followup", "agentctl.drift_red"
EVENT_ESCAPE = "agentctl.check_escape"
EVENT_OF_SOURCE = {"followup": EVENT_FOLLOWUP, "escape": EVENT_ESCAPE}
CHECK_RECORDS = (EVENT_CHECK, EVENT_FOLLOWUP, EVENT_ESCAPE)
SHIP_BATCH = 500
NUMERIC = ("start", "end", "duration_s", "queue_s", "fixed_after_s")
INTEGER = ("schema", "run_id", "attempt")
RECORD_DEFAULTS = ("refused", "note", "host", "queue_s", "duration_s", "sha", "branch", "next_sha", "kind", "of_source", "ckey", "cleared_by", "fix_sha", "fixed_after_s")
EVENT_ONLY = ("record", "source_of", "_time", "_msg", "_stream", "_stream_id", "change", "covered")


class LogStore(Protocol):
    """The store events are kept in: `can_insert` says whether a post can be made now without a prompt (`down_reason` why
    not), `available` whether a QUERY can (reads ride the ssh master: `/select` is behind a Google login), `events` the
    stored events of the named records at or after `since` (fields as text, as VictoriaLogs returns them)."""

    def available(self) -> bool: ...

    def can_insert(self) -> bool: ...

    def down_reason(self) -> str: ...

    def insert(self, lines: list[dict[str, Any]]) -> None: ...

    def events(self, records: tuple[str, ...], since: float) -> list[dict[str, Any]]: ...


class ShippedKeys(Protocol):
    def read(self) -> set[str]: ...

    def add(self, keys: Iterable[str]) -> None: ...


class InMemoryLogStore:
    """The fake: lines posted (as text fields, like the real store returns them); `up` False is a store out of reach."""

    def __init__(self, up: bool = True) -> None:
        self.up = up
        self.lines: list[dict[str, Any]] = []
        self.fail_after: int | None = None

    def available(self) -> bool:
        return self.up

    def can_insert(self) -> bool:
        return self.up

    def down_reason(self) -> str:
        return "no live ssh master for monitoring-1"

    def insert(self, lines: list[dict[str, Any]]) -> None:
        if self.fail_after is not None and len(self.lines) >= self.fail_after:
            raise OSError("store refused")
        self.lines += [{k: v if isinstance(v, str) else str(v) for k, v in x.items()} for x in lines]

    def events(self, records: tuple[str, ...], since: float) -> list[dict[str, Any]]:
        return [x for x in self.lines if x.get("record") in records and _epoch(x) >= since]


class InMemoryShippedKeys:
    def __init__(self) -> None:
        self.keys: set[str] = set()

    def read(self) -> set[str]:
        return set(self.keys)

    def add(self, keys: Iterable[str]) -> None:
        self.keys.update(keys)


def _epoch(line: dict[str, Any]) -> float:
    from agentctl.timefmt import iso_epoch
    return iso_epoch(line.get("_time")) or 0.0


def check_event(r: CheckRec) -> dict[str, Any]:
    """A record as a VictoriaLogs line: `record: agentctl.check` (or agentctl.check_followup), its time the record's own end.
    It carries what a LogsQL `stats` needs and the Python view derives alike: `ckey` (the coverage row), `change` (the change
    across its attempts), `covered` (main / landing / none: what runs the check again after landing)."""
    at = float(r.get("end") or r.get("start") or 0)
    record = EVENT_OF_SOURCE.get(str(r.get("source")), EVENT_CHECK)
    ckey = r.get("ckey") if record != EVENT_CHECK else coverage_key(str(r.get("level")), str(r.get("source")), str(r.get("check")))
    covering = covered_by(str(ckey))
    return {**{k: v for k, v in r.items() if v is not None}, "record": record,
            "source_of": r.get("source"), "source": "agentctl", "ckey": ckey, "change": change_slug(r.get("id")),
            "covered": covering.split(":")[0] if covering else "none", "_time": iso_at(at),
            "_msg": f"{record} {r.get('workflow')}/{r.get('check')} {r.get('id')}: {r.get('outcome')}"}


def event_record(line: dict[str, Any]) -> CheckRec:
    """The inverse of check_event: a stored line (every field text) back as the record it was made from."""
    rec: CheckRec = {k: v for k, v in line.items() if k not in EVENT_ONLY}
    rec["source"] = line.get("source_of")
    for k in NUMERIC:
        rec[k] = float(rec[k]) if rec.get(k) not in (None, "") else None
    for k in INTEGER:
        rec[k] = int(float(rec[k])) if rec.get(k) not in (None, "") else None
    return {**{k: None for k in RECORD_DEFAULTS}, **rec}


def drift_red_event(row: dict[str, Any], red_id: str) -> dict[str, Any]:
    """A closed drift red of Main (driftredstats.drift_red_row) as a line, its time the red's opening."""
    return {"record": EVENT_DRIFT, "source": "agentctl", "key": f"drift:{red_id}", "_time": iso_at(float(row["opened_at"])),
            "sha": row["sha"], "state": row["state"], "jobs": ",".join(row["jobs"]), "hours_to_fix": row["hours_to_fix"],
            "_msg": f"{EVENT_DRIFT} {row['sha'][:10]}: {row['state']}"}


def _unstored(todo: list[dict[str, Any]], store: LogStore, shipped: ShippedKeys, records: tuple[str, ...]) -> list[dict[str, Any]]:
    """The events to post: with no key noted yet (a first run, or the note lost) the store is asked which it holds, noted, and
    those left out, so a replay posts nothing twice."""
    if shipped.read() or not store.available():  # reads need the ssh master: without one a replay may double a line
        return todo
    held = {str(x.get("key")) for x in store.events(records, 0.0)}
    shipped.add(held)
    return [e for e in todo if e["key"] not in held]


def _post(todo: list[dict[str, Any]], store: LogStore, shipped: ShippedKeys, sent: list[int]) -> None:
    """Post a batch at a time, noting each once stored; `sent` counts the events stored so a failure keeps the count."""
    for i in range(0, len(todo), SHIP_BATCH):
        batch = todo[i:i + SHIP_BATCH]
        store.insert(batch)
        shipped.add(e["key"] for e in batch)
        sent[0] += len(batch)


def ship(events: list[dict[str, Any]], store: LogStore, shipped: ShippedKeys, records: tuple[str, ...] = CHECK_RECORDS + (EVENT_DRIFT,),
         lag: Optional[ShipLag] = None, now: float = 0.0) -> dict[str, int]:
    """Post the events whose key is not noted shipped: {shipped, pending}. A store out of reach (or one that fails mid-way)
    leaves the rest pending for the next call; the local log still holds everything. With `lag`, each call notes how long the
    backlog has stood and why, for the status page (`now`, read once by the caller)."""
    out, reason = _ship(events, store, shipped, records)
    if lag is not None:
        lag.write(lag_state(lag.read(), out["pending"], now, reason))
    return out


def _ship(events: list[dict[str, Any]], store: LogStore, shipped: ShippedKeys, records: tuple[str, ...]) -> tuple[dict[str, int], str]:
    noted = shipped.read()
    todo = [e for e in events if e["key"] not in noted]
    if not todo:
        return {"shipped": 0, "pending": 0}, ""
    if not store.can_insert():
        return {"shipped": 0, "pending": len(todo)}, store.down_reason()
    sent = [0]
    try:
        todo = _unstored(todo, store, shipped, records)
        _post(todo, store, shipped, sent)
    except Exception as e:  # the rest waits for the next call
        note_failure("events could not be shipped to VictoriaLogs", e)
        return {"shipped": sent[0], "pending": len(todo) - sent[0]}, f"post failed: {str(e)[:100]}"
    return {"shipped": sent[0], "pending": 0}, ""
