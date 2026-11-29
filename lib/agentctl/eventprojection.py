# agentctl, part `eventprojection`: what the server's tick does with the events: the inbox entries and alerts they project.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import os
import re
from typing import Any
from agentctl.ids import stamp
from agentctl.timefmt import iso_at
from agentctl.core import attempt, print_error
from agentctl.procs import safe_cwd
from agentctl.inboxentry import inbox_kind
from agentctl.alerts import alert_write
from agentctl.inboxdir import inbox_dir


# ---------------------------------------------------------------- events -> the inbox (design §8.2; phase 1 step 7)
# The PROJECTOR writes one inbox entry, in today's format, for each event with an audience or a severity other than
# info -- its verdict line (refs.verdict) or its text, the audience's worktree as its cwd, its tail and exit; the entry
# id carries the event's seq, so a repeated pass writes nothing twice. The NOTIFIER sends a macOS notification for
# an item's live severity=escalate event (notify_escalations: one per item, notified_at once delivered). Both run in the processor's loop; `agentctl inbox`, `inbox wait`,
# the orchestrator's routing and the status line read the inbox as before.
def _event_id(ev: dict[str, Any]) -> str:
    """The inbox entry id of an event: its time, its seq and its kind, so a repeated pass writes nothing twice."""
    return (stamp("event", ev["at"])
            + f"-ev{ev['seq']}-{re.sub(r'[^a-z]+', '-', ev['kind'])}")


def _verdict_of(ev: dict[str, Any]) -> Any:
    """The line an event tells: its verdict, else its text, else its kind."""
    return (ev.get("refs") or {}).get("verdict") or ev.get("text") or ev["kind"]


def _owner_of(aud: dict[str, Any]) -> Any:
    """Whose entry it is: the audience's session, else its worktree."""
    return aud.get("session") or aud.get("worktree") or "?"


def _inbox_record(ev: dict[str, Any], eid: str) -> dict[str, Any]:
    """The inbox entry, in today's format, of event ev (its audience, its verdict line or text, its tail and exit)."""
    aud, refs = ev.get("audience") or {}, ev.get("refs") or {}
    verdict = _verdict_of(ev)
    final = refs.get("final", True)
    rec = {"id": eid, "time": iso_at(ev["at"]),
           "at": ev["at"], "command": refs.get("command") or ev["kind"].split(".")[0], "argv": [],
           "cwd": aud.get("worktree") or safe_cwd(), "pid": os.getpid(), "final": final,
           "exit": refs.get("exit", 0 if ev["severity"] == "info" else 1), "verdict": verdict,
           "kind": inbox_kind(verdict, final), "owner": _owner_of(aud),
           "claude_pid": aud.get("claude_pid"), "verdicts": [verdict], "tail": list(refs.get("tail") or [])[-25:],
           "event": ev["seq"], "entry": refs.get("entry"), "item_type": ev.get("item_type"),
           "item_id": ev.get("item_id")}
    if refs.get("alert_item"):  # one item, several audiences (reverts.py: the lander's and the orchestrator's)
        rec["alert_item"] = refs["alert_item"]
    return rec


def _new_inbox_record(ev: dict[str, Any]) -> tuple[dict[str, Any], str] | None:
    """(the inbox entry of event ev, the inbox directory), None when it has none to write: no audience and info only (or
    no_inbox: a reminder, ask.py, is a notification alone -- the owner's ONE inbox entry for the red was written when
    told), or already written."""
    aud, refs = ev.get("audience") or {}, ev.get("refs") or {}
    if (not aud and ev["severity"] == "info") or refs.get("no_inbox"):
        return None
    eid = _event_id(ev)
    d = inbox_dir()
    if os.path.exists(os.path.join(d, eid + ".json")):
        return None
    return _inbox_record(ev, eid), d


def _write_alert(st: Any, ev: dict[str, Any], rec: dict[str, Any], d: str) -> bool:
    """THE ALERT MODEL: ev's entry routed, merged into its item's live alert. False when it could not be written."""
    red = attempt(lambda: st.item("red", ev["item_id"]) if ev.get("item_type") == "red" and ev.get("item_id") else None,
                  None, catch=(Exception,))
    try:
        alert_write(rec, st=st, red=red, d=d)
        return True
    except OSError as ex:  # the cursor stays before it: written at the next cycle, never lost
        print_error(f"projector: could not write {rec['id']} ({ex})")
        return False


def project_events(store: Any) -> int:
    """Write the inbox entries of the events since the projector's cursor; returns how many."""
    st = store
    cur = int(st.meta_get("projector_seq", 0) or 0)
    n = 0
    for ev in st.events(after=cur):
        new = _new_inbox_record(ev)
        if new:
            if not _write_alert(st, ev, *new):
                break
            n += 1
        cur = ev["seq"]
    st.meta_set("projector_seq", cur)
    return n


