# agentctl, part `alertroute`: an alert's kind and audience: which item an inbox entry is, whom it reaches (the owner, its author, a fixer), at what tier
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.clock import epoch_now
import os
import re
from contextlib import suppress
from typing import Any, Protocol
from agentctl.core import attempt
from agentctl.ports import ItemStore
from agentctl.conditions import CONDITION_KINDS
from agentctl.escalationtable import FIXER_AT_WORK
from agentctl.inboxentry import INBOX_COMMANDS, inbox_kind
from agentctl.redrepos import red_family
from agentctl.statemachines import machine_state
from agentctl.redrecord import lease_is_live, red_lease
from agentctl.owners import owner_alive
from agentctl.silenceread import silenced_items
from agentctl.watchknobs import knob_alert_after, knob_alert_red_owner_level


ALERT_OWNER_KINDS = {"BLOCKED", "RED_BUDGET", "UNLANDED_ORPHAN", "ORPHAN_SUBMITTED", "REVERT_NOTICE", "EXCEPTION_REVIEWED", "REWORK_NOTICE", "POLICY_DECIDED", "NEVER_GREEN", "STAYED_RED", "MEMORY_GUARD"}  # a decision, what its bounded fixer


# left undone, recovery queueing somebody's work (its owner may need to stop it), or a revert to route (reverts.py)
ALERT_AUTHOR_KINDS = {"NOT_LANDED", "PRECHECK_REFUSED", "RED", "RED_AUTHOR", "FIX_FAILED", "FIX_NOT_COUNTED", "BRANCH_RED", "RED_REVERT",
                      "REVERTED", "REWORK", "RED_BLAME", "RED_RELAND", "ENDED", "USAGE", "UNKNOWN", "STALLED"}


# a change's final verdict to its author (review round 7: routed `info`, a LANDED reached no `inbox wait --audience
# author` -- 2b8927680's author waited 3000 s for it). Each is an entry of its own, under its change's id: it closes
# its worktree's live land alert and is never one itself (a later change's NOT LANDED would merge into it, over its
# id). A command's own reply (with_inbox) stays `info`: it printed it.
ALERT_AUTHOR_VERDICT_KINDS = {"LANDED", "SUPERSEDED", "CHANGE_CANCELLED"}


ALERT_FIXER_KINDS = {"FIXER_FAILED", "DIAGNOSED", "RED_DISPATCHED", "ORPHAN_FIXER", "LAUNCH_FAILED", "RED_FLAKE",
                     "LANDER_REVIVED", "RELANDING", "FIX_UNVERIFIED", "NETWORK"}


ALERT_RED_KINDS = {"RED_UNCLAIMED", "RED_STARVED", "RED_ESCALATE"}  # whose audience depends on who holds the red


# a condition the machinery repairs itself is the owner's only once it outlives its bound (the hysteresis's second half)
ALERT_CONDITION_OWNER_AFTER = {"INVARIANT": 1800, "STALLED": 3600, "NETWORK": 3600, "UNKNOWN": 3600}


ALERT_SELF_HEALING_INVARIANTS = {"W5", "WM", "W7"}  # heartbeat gaps: the processor/maintain/watchdog beat again


class RoutingStore(ItemStore, Protocol):
    """What routing an alert reads of the store beyond its items: a lease row by key (a red's, an owner's)."""

    def get(self, key: str) -> dict[str, Any] | None: ...


RUN_REF = re.compile(r"((?:[\w.-]+/)?[A-Za-z][\w .()/-]*? #\d+)")


def alert_kind_of(rec: dict[str, Any]) -> str:
    return rec.get("kind") or inbox_kind(rec.get("verdict"), rec.get("final", True))


def alert_is_reply(rec: dict[str, Any]) -> bool:
    """A command's own verdict to the agent that ran it (with_inbox). Old entries carry no flag: a land/watch/wait
    command's crash, signal or bare exit is one."""
    if "reply" in rec:
        return bool(rec["reply"])
    return rec.get("command") in INBOX_COMMANDS and bool(re.match(r"(crashed:|exited:|ended by signal|exit \d+ with no "
                                                                  r"verdict)", str(rec.get("verdict") or "")))


def alert_run_ref(verdict: str | None) -> str | None:
    """The run a red-ish line names (`Main #2123`, `core Main Pipeline #699`), or None."""
    body = str(verdict or "").split(": ", 1)[-1] if ": " in str(verdict or "") else str(verdict or "")
    m = RUN_REF.search(body)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else None


def _item_invariant(rec: dict[str, Any], kind: str, v: str, wt: str) -> str | None:
    if kind != "INVARIANT":
        return None
    m = re.match(r"INVARIANT (\w+)", v)
    return f"condition:invariant-{m.group(1)}" if m else "condition:invariant"


def _item_land(rec: dict[str, Any], kind: str, v: str, wt: str) -> str | None:
    if kind in ("NOT_LANDED", "LANDED", "SUPERSEDED", "CHANGE_CANCELLED") or (kind in ("WAITING", "QUEUED", "HELD") and rec.get("command") == "land"):
        return f"wt:{wt}:land" if wt else f"change:{rec.get('entry')}"
    return None


def _item_watch(rec: dict[str, Any], kind: str, v: str, wt: str) -> str | None:
    if kind in ("RED", "OK", "STALLED") and rec.get("command") in ("land", "watch"):
        run = alert_run_ref(v) if kind == "RED" else None
        return f"wt:{wt}:watch" + (f":{run}" if run else "")
    return None


def _item_reply(rec: dict[str, Any], kind: str, v: str, wt: str) -> str | None:
    if kind in ("ENDED", "USAGE", "UNKNOWN") and alert_is_reply(rec):
        return f"wt:{wt}:cmd:{rec.get('command')}"
    return None


def _item_run(rec: dict[str, Any], kind: str, v: str, wt: str) -> str | None:
    run = alert_run_ref(v) if kind not in ("OTHER",) else None
    if run and (kind.startswith(("RED", "FIX")) or kind in ALERT_FIXER_KINDS | ALERT_RED_KINDS | {"BLOCKED", "DIAGNOSED"}):
        return f"run:{run}"
    return None


def _item_orphan(rec: dict[str, Any], kind: str, v: str, wt: str) -> str | None:
    if kind != "UNLANDED_ORPHAN":
        return None
    m = re.search(r"(~?/\S+)", v)
    return f"orphan:{m.group(1).rstrip(':,;')}" if m else f"text:{alert_norm(v)}"


def _alert_worktree(rec: dict[str, Any]) -> str:
    """The record's cwd, resolved when it is absolute."""
    cwd = rec.get("cwd") or ""
    return os.path.realpath(cwd) if cwd and os.path.isabs(cwd) else cwd


ALERT_ITEM_RULES = (_item_invariant, _item_land, _item_watch, _item_reply, _item_run, _item_orphan)  # the first that names it wins


def alert_item(rec: dict[str, Any]) -> str:
    """The ITEM an entry is about: what keeps it to one live alert, and what its self-close probes."""
    if rec.get("alert_item"):
        return rec["alert_item"]
    kind, v = alert_kind_of(rec), str(rec.get("verdict") or "")
    if rec.get("item_type") and rec.get("item_id") and rec["item_type"] != "change":
        return f"{rec['item_type']}:{rec['item_id']}"
    wt = _alert_worktree(rec)
    for rule in ALERT_ITEM_RULES:
        item = rule(rec, kind, v, wt)
        if item is not None:
            return item
    return f"text:{wt}:{alert_norm(v)}"


def alert_norm(v: str | None) -> str:
    return re.sub(r"[0-9a-f]{7,40}|\d+", "N", str(v or "").splitlines()[0] if v else "")[:120]


def _fixers_hold(st: RoutingStore | None, red: dict[str, Any], t: float) -> bool:
    """Someone holds the red's lease, or its family's owner session is alive; True too when the store cannot tell now
    (the fixers', the next round asks again)."""
    if st is None:
        return True
    d = red.get("data") or {}
    try:
        if lease_is_live(st.get(red_lease(d.get("key") or red["id"])), t):
            return True
        fam = red_family(d)
        return bool(fam and owner_alive(st, fam, t))
    except Exception:
        return True


def alert_red_audience(rec: dict[str, Any], red: dict[str, Any] | None, st: RoutingStore | None, t: float) -> str:
    """Who must act on a red escalation (UNCLAIMED, STARVED, ESCALATE): the fixer machinery while anyone holds the red,
    its family's owner session is alive, or it has had fewer than ALERT_RED_OWNER_LEVEL offer rounds; the owner once
    nobody can take it. ESCALATE (a deep investigation offered: a dispatch follows) is the fixers' always."""
    kind = alert_kind_of(rec)
    if red is None:
        return "fixer"  # no item to judge by (an old entry): the next escalation of a live red routes it properly
    with suppress(KeyError, ValueError):
        if machine_state("red", red["state"]).terminal:
            return "info"
    if kind == "RED_ESCALATE":
        return "fixer"
    if _fixers_hold(st, red, t):
        return "fixer"
    return "owner" if int(red.get("level") or 0) >= knob_alert_red_owner_level() \
        else "fixer"


def alert_condition_audience(kind: str, rec: dict[str, Any], opened_at: float | None, t: float) -> str:
    """A condition's: the owner's at once unless the machinery repairs it itself (a heartbeat invariant, a tunnel, the
    network, an unreadable gate), then only once open past its bound -- and never while its red's fixer is at work."""
    v = str(rec.get("verdict") or "")
    if FIXER_AT_WORK in v:  # a red-covered condition whose red's fixer works on it (escalationtable.py): the fixers'
        return "fixer"
    if kind == "INVARIANT":
        m = re.match(r"INVARIANT (\w+)", v)
        if not m or m.group(1) not in ALERT_SELF_HEALING_INVARIANTS:
            return "owner"
    bound = ALERT_CONDITION_OWNER_AFTER.get(kind)
    if bound is None:
        return "owner"
    return "owner" if opened_at and t - float(opened_at) >= knob_alert_after(kind, bound) else "fixer"


def _stated_audience(rec: dict[str, Any], kind: str) -> str | None:
    """The audience the entry itself settles, whatever its item: not final -> info; a decision awaited -> owner; a
    command's own reply -> its author (a kind that is the machinery's own), else info. None: the kind decides."""
    if not rec.get("final", True):
        return "info"
    if kind == "BLOCKED" or "WAITING ON YOU" in str(rec.get("verdict") or ""):
        return "owner"
    if alert_is_reply(rec) and kind not in ALERT_OWNER_KINDS:
        return "author" if kind in ALERT_AUTHOR_KINDS | ALERT_FIXER_KINDS | ALERT_RED_KINDS | {"INVARIANT"} else "info"
    return None


def _kind_audience(kind: str) -> str:
    """The audience a kind alone gives (no red, no condition to judge)."""
    if kind in ALERT_OWNER_KINDS:
        return "owner"
    if kind in ALERT_AUTHOR_KINDS | ALERT_AUTHOR_VERDICT_KINDS:
        return "author"
    return "fixer" if kind in ALERT_FIXER_KINDS else "info"


def _red_of(red: dict[str, Any] | None, st: RoutingStore | None, item: str) -> dict[str, Any] | None:
    """The red the record is judged by: the one given, else its item's red read from the store (None when unreadable)."""
    if red is None and st is not None and item.startswith("red:"):
        return attempt(lambda: st.item("red", item[4:]), None, catch=(Exception,))
    return red


def _condition_opened(rec: dict[str, Any], condition: dict[str, Any] | None) -> float | None:
    """When the condition opened: its data's stamp, else the record's first sighting or its own time."""
    return (condition or {}).get("opened_at") or rec.get("first_at") or rec.get("at")


def alert_route(rec: dict[str, Any], st: RoutingStore | None, t: float, red: dict[str, Any] | None = None,
                condition: dict[str, Any] | None = None) -> tuple[str, str]:
    """(audience, item) of an inbox record. st: the store to judge reds by (None: judge by the record alone);
    condition: the open condition's data when the record is a condition's entry. A red or scheduled workflow
    the owner silenced (silence.py) is never the owner's: `info`, its record kept for the status."""
    aud, item = _route(rec, st, t, red, condition)
    if aud == "owner" and st is not None and item in silenced_items(st, t):
        return "info", item
    return aud, item


def _route(rec: dict[str, Any], st: RoutingStore | None, t: float, red: dict[str, Any] | None,
           condition: dict[str, Any] | None) -> tuple[str, str]:
    """alert_route before the owner's silences."""
    kind = alert_kind_of(rec)
    item = alert_item(rec)
    stated = _stated_audience(rec, kind)
    if stated:
        return stated, item
    if kind in ALERT_RED_KINDS:
        return alert_red_audience(rec, _red_of(red, st, item), st, t), item
    if kind in CONDITION_KINDS and kind not in ALERT_OWNER_KINDS:
        return alert_condition_audience(kind, rec, _condition_opened(rec, condition), t), item
    return _kind_audience(kind), item


def alert_audience(rec: dict[str, Any]) -> str:
    """An entry's audience: its stamp, else routed by the record alone (an entry written before the model)."""
    return rec.get("audience") or alert_route(rec, None, epoch_now())[0]


def alert_tier(rec: dict[str, Any], red: dict[str, Any] | None) -> str:
    """The escalation tier a red alert stands at (a change surfaces it again)."""
    d = (red or {}).get("data") or {}
    return f"{alert_kind_of(rec)}/{d.get('tier') or ''}"


def _event_record(ev: dict[str, Any]) -> dict[str, Any]:
    """The inbox-entry shape of a store event, which the audience is routed on."""
    refs = ev.get("refs") or {}
    verdict = refs.get("verdict") or ev.get("text") or ev["kind"]
    return {"verdict": verdict, "kind": inbox_kind(verdict, refs.get("final", True)), "final": refs.get("final", True),
            "item_type": ev.get("item_type"), "item_id": ev.get("item_id"), "at": ev["at"], "command": refs.get("command")}


def _condition_audience(rec: dict[str, Any], it: dict[str, Any] | None, t: float) -> str:
    d = (it or {}).get("data") or {}
    rec["verdict"] = d.get("text") or rec["verdict"]
    rec["kind"] = d.get("kind") or rec["kind"]
    return alert_route(rec, None, t, condition=d)[0] if rec["kind"] in CONDITION_KINDS else "owner"


def event_audience(st: RoutingStore, ev: dict[str, Any], it: dict[str, Any] | None, t: float) -> str:
    """The audience of a store event (the notifier's question): routed like the inbox entry it projects."""
    rec = _event_record(ev)
    if ev.get("item_type") == "red":
        return alert_route(rec, st=st, t=t, red=it)[0]
    if ev.get("item_type") == "condition":
        silenced = f"condition:{ev.get('item_id')}" in silenced_items(st, t)  # the owner's silence (silence.py): not his
        return "info" if silenced else _condition_audience(rec, it, t)
    if ev.get("item_type") == "change":
        return "owner"  # a change stuck in the pipeline: nobody but the owner unsticks the pipeline
    aud = alert_route(rec, st=st, t=t)[0]
    return "owner" if aud == "info" else aud
