# agentctl, part `redfixerclaim`: a fixer's claim on its reds: its session bound to its record, the note on its lease
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_at
from agentctl.fixerrecords import fixer_session_path, record_session_is
from agentctl.ports import RunsReader
from agentctl.redrecord import lease_is_live, red_lease
from agentctl.leases import LeaseKinds, lease_meta
from agentctl.redtargets import red_targets
from agentctl.redclaimprogress import red_joined_progress


def bind_fixer_session(sid: str | None, record: str | None, now: float) -> str | None:
    """The session -> fixer record binding (reds/sessions/<session id>.json): written by the wrapper once `claude
    agents` names its session, and by the fixer's own first command (`red claim N --fixer <record>`, in its prompt).
    Refused (None) for a record that ended or names another session."""
    if not sid or not record:
        return None
    rec = read_record(record)
    if not rec or rec.get("ended") or not record_session_is(rec, sid, unset=True):
        return None
    write_json(fixer_session_path(sid), {"record": record, "at": iso_at(now)})
    return record


def red_noted(store: Any, items: list[Any], note: str) -> None:
    """A note on reds held by the fixer: progress on each joined to its lease or in its owner's hand (redheldidle.py)."""
    for it in items:
        row = store.get(red_lease(it["data"]["key"]))
        if lease_meta(row).get("joined_at") or LeaseKinds.is_owned(row):
            red_joined_progress(store, row, f"note: {note}")


def _noted_on_lease(own: str, rec: dict[str, Any], note: str) -> tuple[int, list[str]]:
    """The note a fixer writes on its own lease record."""
    rec["note"] = note or rec.get("note") or "working"
    write_json(own, rec)
    return 0, [f"noted on your lease {rec.get('lease')}: {rec['note']}"]


def _held_by_fixer(store: Any, rec: dict[str, Any]) -> Callable[[dict[str, Any]], bool]:
    """Whether a red's lease is the fixer's own (its lease's holder, or the lease it is named by)."""
    primary = store.get(rec["lease"]) if rec.get("lease") else None
    live = lease_is_live(primary, store.clock())
    mine = primary["holder"] if primary is not None and live else None

    def held_by_me(it: dict[str, Any]) -> bool:
        row = store.get(red_lease(it["data"]["key"]))
        return bool(lease_is_live(row, store.clock()) and (row["holder"] == mine or row["name"] == rec.get("lease")))
    return held_by_me


def fixer_claim(store: Any, o_r: Any, target: Any, note: str, own: str, *, runs: RunsReader) -> tuple[tuple[int, list[str]] | None, list[Any], Any]:
    """A claim made inside a dispatched fixer: (the note it wrote when the reds are its own, else None; the reds that are
    not held by it, to claim; the worktree its record names). `red claim N` there used to write the note on its own
    lease and ignore N (2026-10-29)."""
    rec = read_record(own) or {}
    t = str(target).lstrip("#")
    if t in (str(rec.get("run")), str(rec.get("lease") or "").split("/", 1)[-1]):  # its own red, by run or key
        return _noted_on_lease(own, rec, note), [], None
    items = red_targets(store, o_r, target, runs=runs)
    held_by_me = _held_by_fixer(store, rec)
    if not items or all(held_by_me(it) for it in items):
        done = _noted_on_lease(own, rec, note)
        red_noted(store, items or [], rec["note"])
        return done, [], None
    return None, [it for it in items if not held_by_me(it)], rec.get("worktree")
