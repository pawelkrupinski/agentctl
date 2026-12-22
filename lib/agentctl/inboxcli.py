# agentctl, part `inboxcli`: `agentctl inbox`: the owner's entries listed, waited on, matched and acknowledged, and who is asking
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any, Sequence
import json
import argparse
from agentctl.inbox import entry_line
from agentctl.redrecord import red_what
from agentctl.alertroute import alert_condition_audience, alert_red_audience
from agentctl.inboxacknowledge import entries_of_audience, inbox_acknowledge
from agentctl.inboxwait import inbox_wait
from agentctl.core import attempt
from agentctl.silenceread import not_silenced, silenced_items, silenced_keys
from agentctl.redview import red_view
from agentctl.inboxdir import inbox_dir, inbox_entries
from agentctl.ports import Item, RedStore


# THE ESCALATION THAT WAKES SOMEBODY is an event (severity escalate) the notifier delivers once (notified_at). What is
# escalated NOW is level-triggered: every red or condition item whose state escalated and that still sits in it (a red
# offered with nobody taking it, a fix unverified, a condition still open). Taking the red, verifying the fix, the probe
# passing: the item leaves that state and the escalation is gone -- nobody acks a solved problem.
def escalated_now(store: RedStore) -> list[tuple[str, Item, str]]:
    """[(item type, item, words)] of the items escalated and still in that state."""
    st = store
    out = []
    t = st.clock()
    silenced = silenced_keys(st, t)  # a red the owner silenced (silence.py) is not escalated to him
    for it in not_silenced(st.items("red", ["offered", "fix-pending"]), silenced):  # only what is the OWNER's (THE ALERT MODEL, alerts.py)
        if it["level"] and alert_red_audience({"kind": "RED_UNCLAIMED"}, it, st, t) == "owner":
            out.append(("red", it, f"{red_what(it['data'])}: {red_view(st, it)[1]}"))
    for it in not_silenced(st.items("condition", ["open"]), silenced):  # a silenced condition is no escalation either
        d = it["data"]
        if it["level"] and alert_condition_audience(d.get("kind"), {"verdict": d.get("text")}, d.get("opened_at"), t) == "owner":
            out.append(("condition", it, str(it["data"].get("text") or it["data"].get("kind"))))
    return out


def escalation_line(es: Sequence[tuple[str, Item, str]]) -> str:
    if not es:
        return ""
    first = re.sub(r"\s+--\s+`.*$", "", es[0][2])[:90]
    return f"ESCALATED: {len(es)} ({first}{'; …' if len(es) > 1 else ''})"


def entry_ids(e: dict[str, Any]) -> list[str]:
    """The change ids an inbox entry carries: its own, and those of the verdicts merged into it (alert_write)."""
    return [x for x in [e.get("entry")] + list(e.get("entries") or []) if x]


def cmd_inbox(a: argparse.Namespace, store: Any) -> int:
    if a.ids[:1] == ["escalated"]:  # the status line's: what is escalated now (the notifier already told) -- bold
        line = escalation_line(escalated_now(store))
        if line:
            print(line)
        return 0
    if a.ids[:1] == ["wait"]:
        return inbox_wait_command(a, store)
    now = store.clock()
    entries = inbox_matches(a, now, attempt(lambda: silenced_items(store, now), frozenset(), catch=(Exception,)))
    if getattr(a, "count", False):  # every match: a count capped by the listing's --limit read "30 unread" for 44
        print(len(entries))
        return 0
    entries = entries[-a.limit:] if a.limit else entries
    inbox_print(a, entries)
    if a.ack and entries:
        inbox_acknowledge(a, entries, now)
    return 0


def inbox_wait_command(a: argparse.Namespace, store: Any) -> int:
    """`agentctl inbox wait [--kinds K,...] [--audience A,...] [--since-ack] [--timeout S] [--forever]`."""
    if a.ids[1:]:
        print("usage: agentctl inbox wait [--kinds K,...] [--audience A,...] [--since-ack] [--timeout S] [--forever]")
        return 2
    return inbox_wait(a.kinds, a.since_ack, a.timeout, a.verbose, getattr(a, "forever", False),
                      audience=getattr(a, "audience", None) or "owner",
                      silenced=lambda now: attempt(lambda: silenced_items(store, now), frozenset(), catch=(Exception,)))


def inbox_matches(a: argparse.Namespace, now: float, silenced: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """The inbox entries the audience, the ids and `--unread` of the command line select, oldest first. `--unread` leaves
    out the entries of the items the owner silenced (silence.py): they are not his to read while it lasts."""
    entries = entries_of_audience(inbox_entries(), getattr(a, "audience", None), now)
    if a.ids:
        entries = [e for e in entries if entry_named_by(e, a.ids)]
    return [e for e in entries if not e["read"] and e.get("item") not in silenced] if a.unread else entries


def entry_named_by(e: dict[str, Any], ids: list[str]) -> bool:
    """Whether inbox entry e is the one any of `ids` names: by the start of its id, or the end of one of its ids."""
    return any(e["id"].startswith(i) or any(x.endswith(i) for x in entry_ids(e)) for i in ids)


def inbox_print(a: argparse.Namespace, entries: list[dict[str, Any]]) -> None:
    """The entries as JSON, as lines (with their tails under --verbose), or the one line saying there are none."""
    if a.json:
        print(json.dumps(entries, indent=1))
    elif not entries:
        print("inbox: no " + ("unread " if a.unread else "") + f"entries ({inbox_dir()})")
    else:
        for e in entries:
            inbox_print_entry(e, a.verbose)


def inbox_print_entry(e: dict[str, Any], verbose: bool) -> None:
    print(entry_line(e))
    for line in (e.get("tail") or []) if verbose else []:
        print(f"    {line}")


