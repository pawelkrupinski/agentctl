# agentctl, part `reddispatch`: the dispatcher's capacity: the fixers alive, the family holder, the lease meta and the backoff a red waits out
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Sequence
from agentctl.statemachines import StaleVersion, open_items
from agentctl.redknobs import knob_red_fixers, knob_red_starve
from agentctl.procs import socket_host
from agentctl.agewords import fmt_age
from agentctl.redrepos import red_identity
from agentctl.redrecord import lease_is_live, red_active
from agentctl.leases import LeaseKinds
from agentctl.redqueuefamily import red_queue_family
from agentctl.verdict import not_started_words
from agentctl.timefmt import local_hhmm
from agentctl.ports import Item, RedStore


# -- the dispatcher (the phase-2 shape: offers and leases only)
def red_fixers_alive(store: RedStore, t: float) -> list[dict[str, Any]]:
    """One row per live FIXER (a fixer holding several reds' leases counts once)."""
    out: dict[str, dict[str, Any]] = {}
    for r in store.list("red/"):
        if lease_is_live(r, t) and LeaseKinds.is_session(r):
            out.setdefault(r["holder"], r)
    return list(out.values())


RED_MODEL = 2  # the store's red data model (meta red_model): 2 = the queue (item 5); red_migrate brings older data up


def red_migrate(store: RedStore) -> int:
    """IN-PLACE MIGRATION to RED_MODEL, once per store (meta red_model), run by the tick: every open red gets its
    identity fields (signature, family). The capacity classes' lease meta (`slot`) needs nothing: it is no longer read,
    and a fixer's lease ends with it. Idempotent; a red another writer moved meanwhile is done at the next tick.
    Returns how many reds it updated."""
    if int(store.meta_get("red_model", "1") or 1) >= RED_MODEL:
        return 0
    n, left = 0, 0
    for it in open_items(store, "red"):
        want = red_identity(it["data"])
        if want.items() <= it["data"].items():
            continue
        try:
            store.update_item("red", it["id"], it["version"], want)
            n += 1
        except StaleVersion:
            left += 1
    if not left:
        store.meta_set("red_model", RED_MODEL)
    return n


def red_cap() -> int:
    return int(knob_red_fixers())


def red_capacity(store: RedStore, waited: float, t: float,
                 alive: Sequence[dict[str, Any]] | None = None) -> tuple[bool, str | None]:
    """(True, None) when a fixer may start now (fewer than RED_FIXERS alive), else (False, why): what it waits for and
    WHEN, `STARVED: ...` past RED_STARVE."""
    alive = red_fixers_alive(store, t) if alive is None else alive
    n, cap = len(alive), red_cap()
    if n < cap:
        return True, None
    first = min(alive, key=lambda r: float(r.get("max_until") or r.get("expires_at") or 0)) if alive else None
    eta = f"; next slot when {first['holder']} ends by {local_hhmm(float(first.get('max_until') or first.get('expires_at') or 0))}" \
        if first else ""
    starve = knob_red_starve()
    head = f"capacity {n}/{cap}, waiting {fmt_age(waited)}"
    if waited >= starve:
        return False, f"STARVED: {head}, past its {fmt_age(starve)} window{eta}"
    return False, head + eta


def red_family_holder(store: RedStore, fam: str | None, t: float, active: dict[str, Item] | None = None) -> dict[str, Any] | None:
    """The live primary lease on a red of queue family fam, or None: a fixer's own (not a sibling), or a CLAIM made
    inside a dispatched fixer (`red claim <M>` there: its record on the lease, 2026-11-07 -- the dispatcher started a
    second owner session beside the consolidated non-gate fixer). An interactive session's claim takes ONLY its red,
    never its family (the owner, 2026-11-08): family holding is for the sessions agentctl itself starts."""
    if not fam:
        return None
    active = active if active is not None else red_active(store)
    for row in store.list("red/"):
        if not lease_is_live(row, t) or not LeaseKinds.holds_family(row):
            continue
        it = active.get(row["name"].split("/", 1)[1])
        if it and red_queue_family(it["data"]) == fam:
            return row
    return None  # a holder is ONLY a live lease


def red_backoff_why(d: dict[str, Any], after: float) -> str:
    """Why red (data d) waits until `after`: claude's spent usage limit, or fixers that never got going (the last error)."""
    at, hist = local_hhmm(after), d.get("history") or []
    if hist and str(hist[-1].get("outcome")).startswith("LIMITED"):
        return f"claude's usage limit is spent: the next fixer at {at}"
    last = next((w for w in (not_started_words(h.get("outcome")) for h in reversed(hist)) if w is not None), "")
    return f"its last {d.get('start_failures')} fixer(s) never got going; the next at {at}" + (
        f"; launch error: {last[:240]}" if last else "")


def red_dispatch_meta(pic: dict[str, Any], fam: str | None, owned: bool, off: dict[str, Any], num: int | str | None) -> dict[str, Any]:
    """The lease meta the dispatcher takes a red's offer with; `host`: the machine its wrapper runs on, the only one
    that may judge its pid (holder_work)."""
    return {"kind": "owned" if owned else "fixer", "gate": bool(pic.get("gate")), "family": fam,
            "tier": off["tier"], "run": num, "workflow": pic.get("workflow"), "host": socket_host()}


