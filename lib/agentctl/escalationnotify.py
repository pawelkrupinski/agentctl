# agentctl, part `escalationnotify`: telling the owner of the escalations the event log holds: the stale ones, the failures, one summary of a burst
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import re
from typing import Any, Protocol
from agentctl.statemachines import machine_state
from agentctl.blameknobs import knob_ask_remind_max
from agentctl.core import attempt
from agentctl.notifier import Delivery, notify
from agentctl.ports import RunsReader
from agentctl.notifyurl import notification_url
from agentctl.redask import ask_interval
from agentctl.alertroute import event_audience


NOTIFY_LOOKBACK = 500  # events before the notifier's cursor looked at again: the window W6 reads


NOTIFY_BURST = 3  # more items than this to tell in one pass (a catch-up after a sleep or an outage): ONE summary


def escalation_stale(it: dict[str, Any] | None, ev: dict[str, Any]) -> bool:
    """The escalation no longer describes its item: the item is gone, closed, in another state than the event put it
    in (a red escalated UNCLAIMED and leased since), or re-entered that state after it (a new spell). Nothing to tell."""
    if not it:
        return True
    try:
        if machine_state(ev["item_type"], it["state"]).terminal:
            return True
    except (KeyError, ValueError):
        pass
    if ev.get("to_state") and it["state"] != ev["to_state"]:
        return True
    return float(it.get("entered_at") or 0) > float(ev["at"])


class MetaReader(Protocol):
    """What reading the notifier's last failure takes of the store (store.Store / RemoteStore, a test's fake): a meta value."""

    def meta_get(self, key: str, default: str | None = None) -> str | None: ...


def notify_failure(store: MetaReader) -> dict[str, Any] | None:
    """{at, cause} of the notifier's last failed delivery (both channels failed), or None: invariant WN's reading."""
    try:
        return json.loads(store.meta_get("notify_failed") or "null") or None
    except ValueError:
        return None


def _escalation_line(ev: dict[str, Any]) -> str:
    return (ev.get("refs") or {}).get("verdict") or ev.get("text") or ev["kind"]


class EscalationPass:
    """One pass of the notifier over W6's window of events: what to tell, what to mark untold, and what was delivered."""

    def __init__(self, st: Any, *, runs: RunsReader) -> None:
        self.runs = runs
        self.st = st
        self.delivery = Delivery(True)  # the last notify()'s: why it reached nobody, when it did not
        self.cur = int(st.meta_get("notifier_seq", 0) or 0)
        self.evs = st.events(after=max(0, self.cur - NOTIFY_LOOKBACK), limit=5000)
        self.t = st.clock()
        self.told = attempt(lambda: json.loads(st.meta_get("notify_items") or "{}") or {}, {}, catch=(ValueError,))
        self.items: dict[str, Any] = {}
        self.live: dict[str, Any] = {}
        self.covered: list[Any] = []

    def key_of(self, ev: dict[str, Any]) -> str | None:
        """The key of the item (or event) ev escalates, None when it is covered: its item has moved on (escalation_stale)."""
        if not (ev.get("item_type") and ev.get("item_id")):
            return f"event:{ev['seq']}"
        k = f"{ev['item_type']}:{ev['item_id']}"
        if k not in self.items:
            self.items[k] = self.st.item(ev["item_type"], ev["item_id"])
        if escalation_stale(self.items[k], ev):
            self.covered.append(ev)
            return None
        return k

    def collect(self) -> None:
        """The newest pending escalation of each item into live, every other one into covered."""
        for ev in self.evs:
            if ev["severity"] != "escalate" or ev.get("notified_at"):
                continue
            k = self.key_of(ev)
            if k is None:
                continue
            if event_audience(self.st, ev, self.items.get(k), self.t) != "owner":  # THE ALERT MODEL: only the owner's
                self.covered.append(ev)
                continue
            if k in self.live:
                self.covered.append(self.live[k])
            self.live[k] = ev

    def is_repeat(self, k: str, ev: dict[str, Any]) -> bool:
        """ev repeats the item's last told escalation: the same kind and state, in the same spell."""
        it, prev = self.items.get(k), self.told.get(k) or {}
        return bool(prev and ev["kind"] not in ("red.ask", "red.remind") and prev.get("kind") == ev["kind"]
                    and prev.get("state") == ev.get("to_state") and it is not None
                    and abs(float(prev.get("since") or 0) - float(it.get("entered_at") or 0)) < 1e-6)

    def to_tell(self) -> list[tuple[str, dict[str, Any], bool]]:
        """(key, event, repeat) of each live escalation due: a repeat waits for its reminder schedule (ask_interval)."""
        tell = []
        for k, ev in self.live.items():
            repeat = self.is_repeat(k, ev)
            if repeat and self.t - float((self.told.get(k) or {}).get("at") or 0) < ask_interval(
                    int((self.told.get(k) or {}).get("n") or 1)):
                self.covered.append(ev)
                continue
            tell.append((k, ev, repeat))
        return tell

    def deliver(self, tell: list[Any]) -> tuple[list[Any], int]:
        """(the escalations delivered, the notifications shown): more than NOTIFY_BURST are ONE summary."""
        if len(tell) > NOTIFY_BURST:
            text = f"{len(tell)} escalations: " + "; ".join(re.sub(r"\s+--\s+`.*$", "", _escalation_line(ev))[:70]
                                                            for _k, ev, _r in tell)
            self.delivery = notify(f"agentctl: {len(tell)} escalations (catching up)", text[:220], group="agentctl-summary")
            return (tell if self.delivery else []), (1 if self.delivery else 0)
        done: list[Any] = []
        for k, ev, r in tell:
            url = attempt(lambda: notification_url(ev, self.st, runs=self.runs), None, catch=(Exception,))
            self.delivery = notify(f"agentctl: {ev['kind']}", _escalation_line(ev)[:220], url=url,
                                   group=f"agentctl-{ev.get('item_type')}-{ev.get('item_id')}")
            if not self.delivery:
                break
            done.append((k, ev, r))
        return done, len(done)

    def record(self, done: list[Any]) -> None:
        """Mark the delivered escalations notified and remember each as its item's last told one."""
        for k, ev, r in done:
            self.st.mark_notified(ev["seq"])
            it = self.items.get(k)
            self.told[k] = {"at": self.t, "kind": ev["kind"], "state": ev.get("to_state"),
                            "since": (it or {}).get("entered_at"),
                            "n": int((self.told.get(k) or {}).get("n") or 0) + 1 if r else 1}

    def note_failure(self, tell: list[Any], done: list[Any]) -> None:
        """notify_failed: both channels failed (invariant WN reads it); cleared once nothing is left undelivered."""
        st = self.st
        if len(done) < len(tell):
            st.meta_set("notify_failed", json.dumps({"at": self.t, "cause": self.delivery.cause, "fix": self.delivery.fix,
                                                      "pending": len(tell) - len(done)}))
        elif st.meta_get("notify_failed"):
            st.meta_set("notify_failed", "")

    def run(self) -> int:
        st = self.st
        self.collect()
        tell = self.to_tell()
        for ev in self.covered:
            st.mark_notified(ev["seq"])
        shown = 0
        if tell:
            done, shown = self.deliver(tell)
            self.record(done)
            self.note_failure(tell, done)
        elif st.meta_get("notify_failed"):
            st.meta_set("notify_failed", "")  # nothing left undelivered: no failure stands
        keep = knob_ask_remind_max() * 2
        told = {k: v for k, v in self.told.items() if self.t - float(v.get("at") or 0) < keep}
        st.meta_set("notify_items", json.dumps(told))
        st.meta_set("notifier_ran_at", self.t)  # W6 judges lateness by the passes that ran (invariantduties.inv_w6)
        if self.evs and self.evs[-1]["seq"] > self.cur:
            st.meta_set("notifier_seq", self.evs[-1]["seq"])
        return shown


def notify_escalations(store: Any, *, runs: RunsReader) -> int:
    """ONE LIVE NOTIFICATION PER ITEM (2026-11-03, W6: 152 escalations "not notified" -- five reds re-escalating RED
    UNCLAIMED every 10 min for 5 h, each told on its own, 10-20 s apiece, the notifier 3 h behind and telling the owner
    "no taker" about reds held for an hour). Each pass, over W6's window (not only past the cursor: an event the cursor
    passed unmarked is still handled):
      - an escalation whose item has moved on (escalation_stale: leased, cleared, closed, a new spell) is marked, untold;
      - of one item's pending escalations only the newest is told, the older ones are marked with it;
      - a repeat (same kind and state, same spell, as the item's last told one) waits for the reminder schedule
        (ask_interval: 1 h, 2 h, 4 h, ...) -- marked without a notification before that;
      - more than NOTIFY_BURST items to tell at once: ONE summary notification for all of them;
      - an event is marked only AFTER a delivery got through (notify() True). Both channels failing leaves them unmarked
        and records notify_failed {at, cause, fix}: invariant WN raises ONE condition naming the failed channel's fix;
        W6 defers to it.
    Returns how many notifications were shown."""
    return EscalationPass(store, runs=runs).run()
