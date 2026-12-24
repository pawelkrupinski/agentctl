# agentctl, part `alertrecords`: THE PURE EDITS of an alert's records and index: what each step of alerts.py decides, with no read and no write
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any


def unread(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The entries nobody has read."""
    return [e for e in entries if not e["read"]]


def verdict_matching(pattern: re.Pattern[str], entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The entries whose verdict `pattern` (a compiled regular expression) finds."""
    return [e for e in entries if pattern.search(str(e.get("verdict") or ""))]


def names_audience_and_item(rec: dict[str, Any]) -> bool:
    return bool(rec.get("audience") and rec.get("item"))


def stamped_unread(e: dict[str, Any], aud: object, item: object) -> dict[str, Any]:
    """The entry without its read flag, with its audience, item and counters set."""
    stamped = {k: v for k, v in e.items() if k != "read"}
    stamped.update(audience=aud, item=item)
    stamped.setdefault("count", 1)
    stamped.setdefault("surfaced", 1)
    stamped.setdefault("first_at", stamped.get("at"))
    return stamped


def grouped_by_item(entries: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """{item: its entries}, in the order they come."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        groups.setdefault(e["item"], []).append(e)
    return groups


def with_audience(entries: list[dict[str, Any]], audience: str) -> list[dict[str, Any]]:
    return [e for e in entries if e["audience"] == audience]


def without_audience(entries: list[dict[str, Any]], audience: str) -> list[dict[str, Any]]:
    return [e for e in entries if e["audience"] != audience]


def folded_count(groups: dict[str, list[dict[str, Any]]]) -> int:
    """How many older entries folding `groups` acks: each item keeps its newest."""
    return sum(len(es) - 1 for es in groups.values())


def prior_ask_item(idx: dict[str, Any], rec: dict[str, Any], ask: str) -> str | None:
    """The other item that asked `ask` before (None when none, or rec's own)."""
    prior = (idx.get("asks") or {}).get(ask)
    return prior if prior and prior != rec["item"] else None


def asks_of_open_items(asks: dict[str, str], items: dict[str, str], ask: str) -> dict[str, str]:
    """The asks whose item is still in the index, and `ask` itself."""
    return {k: v for k, v in asks.items() if v in items or k == ask}


def unknown_final_entry(live: dict[str, Any], rec: dict[str, Any]) -> bool:
    """Whether rec is a FINAL verdict of a change the live alert does not know."""
    known = [live.get("entry"), *(live.get("entries") or [])]
    return bool(rec.get("final") and rec.get("entry") and rec["entry"] not in known)


def closed_record(e: dict[str, Any] | None, why: str, now: float) -> dict[str, Any] | None:
    """The record `e` marked closed, None when it is gone or already closed."""
    if not e or e.get("closed"):
        return None
    e["closed"] = {"at": now, "why": why}
    return e


def closed_copy(e: dict[str, Any], why: str, now: float) -> dict[str, Any]:
    """The entry without its read flag, marked closed."""
    rec = {k: v for k, v in e.items() if k != "read"}
    rec["closed"] = {"at": now, "why": why}
    return rec


def changed_audience(e: dict[str, Any], aud: str | None) -> str | None:
    """The probe's audience when it differs from the alert's own."""
    return aud if aud and aud != e.get("audience") else None


def restamped(e: dict[str, Any], aud: str) -> dict[str, Any]:
    """The alert record with its new audience, a resurfacing counted when it became the owner's."""
    if aud == "owner":
        e["surfaced"] = int(e.get("surfaced") or 1) + 1
    e["audience"] = aud
    return e


def said(lines: list[str | None]) -> list[str]:
    """The lines that say something."""
    return [line for line in lines if line]


def probes_of_open_items(probed: dict[str, Any], items: dict[str, str]) -> dict[str, Any]:
    """The probe answers of the items still in the index."""
    return {k: v for k, v in probed.items() if k in items}


def reconciled_of(idx: dict[str, Any]) -> float:
    """The index record's reconciled_at, 0 when absent."""
    return float(idx.get("reconciled_at") or 0)


def item_of_entry(items: dict[str, str]) -> dict[str, str]:
    """{the id of a live alert: its item}."""
    return {eid: item for item, eid in items.items()}
