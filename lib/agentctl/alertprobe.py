# agentctl, part `alertprobe`: probing what an open alert is about: its red, condition, change, trust ask, worktree or store item still needs it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statemachines import MACHINES, machine_state
from agentctl.fixersession import TRUST_ASK_PREFIX, claude_trust_gap
from agentctl.conditions import CONDITION_KINDS, open_conditions
from agentctl.leases import red_block_of
from agentctl.redask import red_ask
from agentctl.alertroute import (
    ALERT_OWNER_KINDS, ALERT_RED_KINDS, alert_condition_audience, alert_kind_of, alert_red_audience)
from agentctl.alertclear import alert_probe_cleared
from agentctl.core import dir_exists


# ---------------------------------------------------------------- the probes: each live alert closes itself
Probed = tuple[str | None, Any]  # (why the alert is closed or None, the audience now or None)


def _red_closed_why(st: Any, it: dict[str, Any], e: dict[str, Any]) -> str | None:
    """Why an alert of kind e's, on the open red it, is over though the red is not."""
    kind, state = alert_kind_of(e), it["state"]
    if kind == "BLOCKED" and state != "blocked-external":  # WAITING ON YOU, but its red waits on nobody now
        return f"its red is {state} now (no longer waiting on you)"  # (resumed, decided, its fix landed)
    if kind == "BLOCKED" and red_ask(it, red_block_of(it, st)) is None:
        # AN ASK IS RETRACTED WITH ITS CONDITION (2026-11-19: `decide vault-movies here`, run off the inbox and the
        # owner-decisions hook, said "no red waits on the movies vault"): its block lapsed or no longer asks the
        # owner, while the red still read blocked-external for a tick -- closed now, not when the red moves on
        return "its question is no longer asked (its block lapsed or waits on no owner action)"
    if kind in ("RED_UNCLAIMED", "RED_STARVED") and state != "offered":
        return f"its red is {state} now (taken)"
    return None


def _probe_red(st: Any, item: str, e: dict[str, Any], t: float) -> Probed:
    it = st.item("red", item[4:])
    if it is None:
        return "its red is gone", None
    if machine_state("red", it["state"]).terminal:
        return f"its red is {it['state']}", None
    why = _red_closed_why(st, it, e)
    if why:
        return why, None
    return None, (alert_red_audience(e, it, st, t) if alert_kind_of(e) in ALERT_RED_KINDS else None)


def _probe_condition(st: Any, item: str, e: dict[str, Any], t: float) -> Probed:
    key = item[len("condition:"):]
    cond = next((c for c in open_conditions(st) if c.get("key") == key or c.get("id") == key), None)
    if cond is None:
        return "its condition closed", None
    kind = alert_kind_of(e)
    if kind in CONDITION_KINDS and kind not in ALERT_OWNER_KINDS:
        return None, alert_condition_audience(kind, e, cond.get("opened_at"), t)
    return None, None


def _probe_change(st: Any, item: str, e: dict[str, Any], t: float) -> Probed:
    it = st.item("change", item[len("change:"):])
    return (f"its change is {it['state']}" if it and it["state"] in ("landed", "superseded", "cancelled") else None), None


def _probe_trust(st: Any, item: str, e: dict[str, Any], t: float) -> Probed:
    """The owner was asked to trust a clone (fixertrust.py trust_asks)."""
    return ("claude trusts it now" if not claude_trust_gap(item[len(TRUST_ASK_PREFIX):]) else None), None


def _probe_worktree(st: Any, item: str, e: dict[str, Any], t: float) -> Probed | None:
    wt = item[3:].split(":", 1)[0]
    return ("its worktree is gone", None) if wt and os.path.isabs(wt) and not dir_exists(wt) else None


def _probe_store_item(st: Any, item: str) -> Probed | None:
    """ANY STORE ITEM WITH A STATE (2026-11-19: issue 55799d's escalation stayed unread a day after the issue was
    closed -- no probe knew `issue:`): an issue, a hold, an explorer flip, a branch red, a batch... -- its alert
    retires once the item is terminal or gone from the store."""
    typ, _, iid = item.partition(":")
    if typ not in MACHINES or not iid:
        return None
    it = st.item(typ, iid)
    if it is None:
        return f"its {typ} is gone", None
    return (f"its {typ} is {it['state']}", None) if machine_state(typ, it["state"]).terminal else None


ALERT_PROBES = (("red:", _probe_red), ("condition:", _probe_condition), ("change:", _probe_change),
                (TRUST_ASK_PREFIX, _probe_trust), ("wt:", _probe_worktree))  # by the item's prefix; None goes on


def alert_probe(st: Any, item: str, e: dict[str, Any], t: float, pass_memo: dict[str, Any] | None = None) -> Probed:
    """(closed why or None, the audience now or None): what the item's own state says of its live alert."""
    for prefix, probe in ALERT_PROBES:
        got = probe(st, item, e, t) if item.startswith(prefix) else None
        if got is not None:
            return got
    if item.startswith("revert-owner:"):  # a revert notice's orchestrator / escalation alert (reverts.py)
        item = "revert:" + item[len("revert-owner:"):].split("/", 1)[0]
    return _probe_store_item(st, item) or (alert_probe_cleared(st, item, e, t, pass_memo if pass_memo is not None else {}), None)
