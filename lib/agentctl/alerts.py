# agentctl, part `alerts`: THE ALERT MODEL -- who must act on what: the alert index (written, acked, closed, reconciled each tick) and `inbox wait`
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statefile import read_record, unlink_file, write_json
from agentctl.filelock import FileLock
from agentctl.watchknobs import knob_alert_quiet_max, knob_alert_reconcile
from agentctl.core import attempt, print_error
from agentctl.texthash import hashlib_sha1
from agentctl.alertroute import ALERT_AUTHOR_VERDICT_KINDS, RoutingStore, alert_kind_of, alert_norm, alert_route, alert_tier
from agentctl.alertprobe import Probed, alert_probe
from agentctl import alertrecords as records
from agentctl.inboxdir import inbox_dir, inbox_entries
import contextlib
import os
import re
from typing import Any, Callable, Generator


# ---------------------------------------------------------------- the alert model (the owner, 2026-11-04)
# 1524 owner-facing alerts in 7 days over 614 items: ~35 needed the owner, ~560 were real but an author's or a fixer's,
# ~930 noise ("fix root causes, make structural fixes"). THE ROOT CAUSE: alerts were emitted per EVENT, from many call
# sites (queue, slots, red, fixer, watchdog...), with no single model of WHO must act on WHAT -- so every retry, offer
# deadline, watch fan-out or tick re-alerted the owner. NOW every inbox entry goes through ONE router (alert_route) on
# its way in -- the inbox writer (inboxentry.InboxWriter) and the event projector both call alert_write -- and:
#   1. every alert is keyed by an ITEM (a red, a change's worktree, a condition, a run an author watched...) and has an
#      AUDIENCE: `author` (the change's/worktree's session), `fixer` (the red's holder, the machinery that self-repairs),
#      `owner`, or `info` (no alert). Only owner-audience alerts reach the owner's `inbox wait`, the notifier and the
#      ESCALATED count: decisions (BLOCKED ON OWNER / WAITING ON YOU), and what nobody else can act on after a bounded
#      attempt (a red nobody holds through ALERT_RED_OWNER_LEVEL offer rounds, no family owner alive; a condition still
#      open past its bound).
#   2. ONE LIVE ALERT PER ITEM: a new event for an item with an unread alert updates that entry in place (its verdict, its
#      count, its time) instead of adding one. It is SURFACED again (shown to its audience once more) only when its
#      audience becomes the owner's or its red's escalation tier changes. It closes by itself when its item's probe
#      clears (reconcile_alerts: the red cleared or taken, the condition closed, the change landed, the worktree gone)
#      or when a closing verdict for its item arrives (LANDED, WATCH OK, FIX OK...): the self-recovering rule.
#      Reminders (1 h / 2 h / 4 h, notify_escalations) only for owner audience.
#   3. the index (inbox.alerts/index.json, beside the inbox: item -> live entry id) is written under a lock; the first use MIGRATES: every unread
#      entry is routed and stamped, and the older unread entries of one item are folded into its newest (acked, counted),
#      so the switch-over floods nobody.
ALERT_INDEX_VERSION = 1
ALERT_CLOSES = {"LANDED": ("land",), "SUPERSEDED": ("land",), "OK": ("watch",), "FIX_OK": ("red",),
                "RED_CLEARED": ("red",), "FIXER_LANDED": ("red",)}
ALERT_SEEN_MAX = 2000       # merged entry ids remembered (a re-projected event is merged once)


# ---------------------------------------------------------------- the index
def alert_home(d: str | None = None) -> str:
    """Beside the inbox, never in it (its readers list *.json and every file there)."""
    return (d or inbox_dir()).rstrip("/") + ".alerts"


def alert_index_path(d: str | None = None) -> str:
    return os.path.join(alert_home(d), "index.json")


@contextlib.contextmanager
def alert_lock(d: str | None = None) -> Generator[None, None, None]:
    with FileLock(os.path.join(alert_home(d), "lock")):
        yield


def alert_index_load(d: str) -> dict[str, Any] | None:
    idx = read_record(alert_index_path(d)) or {}
    return idx if idx.get("v") == ALERT_INDEX_VERSION else None


def alert_index_save(d: str, idx: dict[str, Any]) -> None:
    idx["seen"] = (idx.get("seen") or [])[-ALERT_SEEN_MAX:]
    write_json(alert_index_path(d), idx)


def alert_acked(d: str, eid: str) -> bool:
    return os.path.exists(os.path.join(d, "acked", eid))


def alert_ack(d: str, eid: str) -> None:
    os.makedirs(os.path.join(d, "acked"), exist_ok=True)
    open(os.path.join(d, "acked", eid), "a").close()


def alert_unack(d: str, eid: str) -> None:
    unlink_file(os.path.join(d, "acked", eid))


def alert_items(idx: dict[str, Any]) -> dict[str, str]:
    """The index's open items: {item: the id of its live alert} ({} when it holds none)."""
    return idx.get("items") or {}


def alert_live(d: str, idx: dict[str, Any], item: str, t: float) -> dict[str, Any] | None:
    """The entry of the item's live alert, or None. Reading an alert does not end it: while its item is open (in the
    index, its last event within ALERT_QUIET_MAX) a new event updates it -- read or not -- so an owner who read RED
    UNCLAIMED is not told again by each repeat. Only its probe clearing (or a closing verdict) ends it."""
    eid = alert_items(idx).get(item, "")
    e = alert_entry(d, eid)
    return None if alert_lapsed_now(d, e, eid, t) else e  # read and quiet for a day: its item's next event is news again


def alert_path(d: str, eid: str) -> str:
    """Where the alert `eid`'s entry lives in the inbox directory d."""
    return os.path.join(d, eid + ".json")


def alert_entry(d: str, eid: str) -> dict[str, Any] | None:
    """The entry of the alert `eid`, None when it has no id ("") or no entry."""
    return read_record(alert_path(d, eid)) if eid else None


def alert_lapsed_now(d: str, e: dict[str, Any] | None, eid: str, t: float) -> bool:
    """alert_lapsed for entry e as the inbox has it now: whether it was read, and the day, are read once."""
    return alert_lapsed(e, e is not None and alert_acked(d, eid), t, knob_alert_quiet_max())


def alert_lapsed(e: dict[str, Any] | None, acked: bool, t: float, quiet_max: float) -> bool:
    """An alert whose entry is gone, or that was read (acked) and has been quiet for quiet_max seconds: nothing live."""
    return e is None or (acked and t - float(e.get("at") or 0) > quiet_max)


def _unread_by_item(d: str, t: float) -> dict[str, list[dict[str, Any]]]:
    """{item: [its unread entries]}, each routed and stamped (audience, item, counters); an `info` entry written as it is."""
    stamped = [_stamped_unread(e, t) for e in records.unread(inbox_entries())]
    _write_entries(d, records.with_audience(stamped, "info"))
    return records.grouped_by_item(records.without_audience(stamped, "info"))


def _stamped_unread(e: dict[str, Any], t: float) -> dict[str, Any]:
    """The entry routed (its audience and item kept when it has both) and stamped."""
    aud, item = (e.get("audience"), e.get("item")) if records.names_audience_and_item(e) else alert_route(e, None, t)
    return records.stamped_unread(e, aud, item)


def _write_entries(d: str, entries: list[dict[str, Any]]) -> None:
    for e in entries:
        write_json(alert_path(d, e["id"]), e)


def alert_folded(es: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """An item's unread entries folded into the newest, counted in it: (that entry, the older ones)."""
    es.sort(key=lambda e: (e.get("at") or 0, e["id"]))
    live, older = es[-1], es[:-1]
    if older:
        live.update(count=sum(int(e.get("count") or 1) for e in es), first_at=es[0].get("first_at") or es[0].get("at"),
                    folded=[e["id"] for e in older][-50:])
    return live, older


def _fold_item(d: str, es: list[dict[str, Any]]) -> dict[str, Any]:
    """An item's unread entries folded into the newest (the older ones acked, counted in it), written; that entry."""
    live, older = alert_folded(es)
    for e in older:
        alert_ack(d, e["id"])
    write_json(alert_path(d, live["id"]), live)
    return live


def alert_migrate(d: str, t: float) -> dict[str, Any]:
    """THE SWITCH-OVER: every unread entry routed and stamped (audience, item); one item's older unread alerts folded
    into its newest (acked, counted in it), at `t`. Returns the new index."""
    idx: dict[str, Any] = {"v": ALERT_INDEX_VERSION, "items": {}, "seen": [], "migrated_at": t}
    groups = _unread_by_item(d, t)
    for item, es in groups.items():
        idx["items"][item] = _fold_item(d, es)["id"]
    idx["folded"] = records.folded_count(groups)
    alert_index_save(d, idx)
    return idx


def alert_index(d: str, now: float) -> dict[str, Any]:
    """The index, migrating the inbox the first time, at `now` (call under alert_lock)."""
    idx = alert_index_load(d)
    return idx if idx is not None else alert_migrate(d, now)


# ---------------------------------------------------------------- the write path
def alert_routed(rec: dict[str, Any], st: RoutingStore | None, red: dict[str, Any] | None,
                 condition: dict[str, Any] | None) -> dict[str, Any]:
    """rec with its audience, item and counters set (routed unless it names both), its tier when a red is given."""
    if not records.names_audience_and_item(rec):
        aud, item = alert_route(rec, st=st, t=rec["at"], red=red, condition=condition)
        rec.setdefault("audience", aud)
        rec.setdefault("item", item)
    rec.setdefault("first_at", rec.get("at"))
    rec.setdefault("count", 1)
    rec.setdefault("surfaced", 1)
    return _tiered(rec, red)


def _tiered(rec: dict[str, Any], red: dict[str, Any] | None) -> dict[str, Any]:
    """rec with its tier when a red is given."""
    if red is not None:
        rec.setdefault("tier", alert_tier(rec, red))
    return rec


def alert_merge_ask(d: str, idx: dict[str, Any], rec: dict[str, Any], t: float) -> None:
    """ONE ENTRY PER ASK: the same question under another item (a red's next spell) merges into the live one."""
    ask = alert_ask_digest(rec)
    if ask:
        _merge_known_ask(d, idx, rec, t, ask)


def _merge_known_ask(d: str, idx: dict[str, Any], rec: dict[str, Any], t: float, ask: str) -> None:
    """rec re-targeted to the item that asked `ask` before when that one is still open; the ask now names rec's item."""
    prior = records.prior_ask_item(idx, rec, ask)
    rec["item"] = _open_prior(d, idx, prior, t) or rec["item"]
    idx.setdefault("asks", {})[ask] = rec["item"]
    idx["asks"] = records.asks_of_open_items(idx["asks"], alert_items(idx), ask)


def _open_prior(d: str, idx: dict[str, Any], prior: str | None, t: float) -> str | None:
    """`prior` when it has a live alert nobody has acknowledged, else None."""
    return prior if alert_prior_open(d, idx, prior or "", t) else None


def alert_prior_open(d: str, idx: dict[str, Any], item: str, t: float) -> bool:
    """Whether the item has a live alert nobody has acknowledged."""
    return alert_live(d, idx, item, t) is not None and not alert_acked(d, idx["items"][item])


def alert_fold(live: dict[str, Any], rec: dict[str, Any]) -> None:
    """rec's newest verdict, tail and level folded into the item's live alert: one more count, the last verdicts and
    merged ids kept. The merged entry's change keeps its name on it (2026-11-17 `…-ref-scrapers-2a9c4e`: its NOT
    LANDED merged into an earlier change's alert, and `agentctl inbox <its id>` found nothing)."""
    live.update({k: rec[k] for k in ("verdict", "kind", "tail", "exit", "audience", "time", "at") if k in rec})
    if rec.get("tier"):
        live["tier"] = rec["tier"]
    live["count"] = int(live.get("count") or 1) + 1
    live["verdicts"] = ((live.get("verdicts") or []) + [rec.get("verdict")])[-10:]
    live["merged"] = ((live.get("merged") or []) + [rec["id"]])[-50:]
    entries = live.get("entries") or []
    if rec.get("entry") and rec["entry"] not in [live.get("entry")] + entries:
        live["entries"] = (entries + [rec["entry"]])[-50:]


def alert_is_news_of_another_change(d: str, live: dict[str, Any], rec: dict[str, Any]) -> bool:
    """A FINAL verdict of a change that the live alert (already READ) does not know is an entry of its own: merged, it
    would surface under the old alert's id, behind every cursor a waiter keeps (2026-12-07: 0c55cd's NOT LANDED merged into
    the read alert of 37aae9, 7 h older, and no new entry reached the lander). An UNREAD alert still folds the pile
    (84 identical NOT LANDED in a week), and a change's own repeats fold into its entry."""
    return records.unknown_final_entry(live, rec) and alert_acked(d, live["id"])


def alert_live_for(d: str, idx: dict[str, Any], rec: dict[str, Any], t: float) -> dict[str, Any] | None:
    """The live alert rec folds into, None when it is an entry of its own (alert_is_news_of_another_change)."""
    live = alert_live(d, idx, rec["item"], t)
    return None if live and alert_is_news_of_another_change(d, live, rec) else live


def alert_merged(live: dict[str, Any], rec: dict[str, Any]) -> bool:
    """rec folded into the item's live alert, the owner's counted as surfaced again at a new level. Whether the live
    alert is shown again (an unread one needs no unack)."""
    surface = rec["audience"] == "owner" and (live.get("audience") != "owner"
                                              or (rec.get("tier") and rec.get("tier") != live.get("tier")))
    alert_fold(live, rec)
    if surface:
        live["surfaced"] = int(live.get("surfaced") or 1) + 1
    return bool(surface or rec["audience"] == "author")


def alert_merge_into(d: str, live: dict[str, Any], rec: dict[str, Any]) -> str:
    """Fold rec into the item's live alert; the owner's alert is surfaced again (its count) at a new level. Returns the
    live alert's id."""
    shown_again = alert_merged(live, rec)
    write_json(alert_path(d, live["id"]), live)
    if shown_again:
        alert_unack(d, live["id"])  # shown again: the owner's at a new level; an author's every new verdict
    return live["id"]


def alert_write(rec: dict[str, Any], st: RoutingStore | None, red: dict[str, Any] | None = None,
                condition: dict[str, Any] | None = None, d: str | None = None) -> str:
    """THE ONE WAY AN ENTRY ENTERS THE INBOX: routed (audience, item), merged into its item's live alert when there is
    one, closing what its verdict closes. Returns the id of the entry that carries it (the live one when merged)."""
    d = d or inbox_dir()
    os.makedirs(d, exist_ok=True)
    alert_routed(rec, st, red, condition)
    with alert_lock(d):
        return _write_routed(d, rec)


def _write_routed(d: str, rec: dict[str, Any]) -> str:
    """alert_write's pass under alert_lock, for a routed rec."""
    t = rec["at"]
    idx = alert_index(d, t)
    if rec["id"] in (idx.get("seen") or []):
        return alert_items(idx).get(rec["item"]) or rec["id"]
    alert_merge_ask(d, idx, rec, t)
    kind = alert_kind_of(rec)
    alert_close_families(d, idx, rec, kind, t)
    alone = rec["audience"] == "info" or kind in ALERT_AUTHOR_VERDICT_KINDS  # never merged, never a live alert
    carried = _carry(d, idx, rec, alone, _live_unless_alone(d, idx, rec, alone, t))
    idx.setdefault("seen", []).append(rec["id"])
    alert_index_save(d, idx)
    return carried


def _live_unless_alone(d: str, idx: dict[str, Any], rec: dict[str, Any], alone: bool, t: float) -> dict[str, Any] | None:
    return None if alone else alert_live_for(d, idx, rec, t)


def _carry(d: str, idx: dict[str, Any], rec: dict[str, Any], alone: bool, live: dict[str, Any] | None) -> str:
    """The id of the entry carrying rec: the live alert it merged into, else its own new entry."""
    return alert_merge_into(d, live, rec) if live else alert_file_new(d, idx, rec, alone)


def alert_close_families(d: str, idx: dict[str, Any], rec: dict[str, Any], kind: str, now: float) -> None:
    """Close the alerts this kind of verdict closes (ALERT_CLOSES)."""
    for family in ALERT_CLOSES.get(kind, ()):
        alert_close_family(d, idx, rec, family, f"{kind}: {str(rec.get('verdict'))[:120]}", now)


def alert_file_new(d: str, idx: dict[str, Any], rec: dict[str, Any], alone: bool) -> str:
    """A new inbox entry: its file, and the item's live alert unless it stands alone. Returns its id."""
    write_json(alert_path(d, rec["id"]), rec)
    if not alone:
        idx.setdefault("items", {})[rec["item"]] = rec["id"]
    return rec["id"]


# THE SAME ASK, DELIVERED ONCE (the owner, 2026-11-19: one ask arrived as several unread entries). An owner question is
# keyed by its content too -- the question after WAITING ON YOU, its numbers and reminder count aside -- so a red
# re-offered into a new spell, or its ask re-raised under another item, updates the live entry instead of adding one.
ASK_TEXT = re.compile(r"WAITING ON YOU:\s*(?:REMINDER \d+:\s*)?(.*?)(?:\s+--\s|$)", re.S)


def alert_ask_digest(rec: dict[str, Any]) -> str | None:
    """The content key of an owner ask (None for anything else)."""
    if rec.get("audience") != "owner":
        return None
    m = ASK_TEXT.search(str(rec.get("verdict") or ""))
    if not m or not m.group(1).strip():
        return None
    return hashlib_sha1(alert_norm(" ".join(m.group(1).split())))[:16]


def _family_item_match(family: str, rec: dict[str, Any]) -> Callable[[str], bool]:
    """Whether an index item is one a closing verdict of `family` closes."""
    item = rec.get("item") or ""
    if family == "land":
        return lambda i: i == item
    if family == "watch":
        base = item.split(":watch", 1)[0] + ":watch"
        return lambda i: i == base or i.startswith(base + ":")
    red_item = f"red:{rec['item_id']}" if rec.get("item_id") else None  # red: the run it names, and its red item
    return lambda i: i == item or i == red_item


def alert_close_family(d: str, idx: dict[str, Any], rec: dict[str, Any], family: str, why: str, now: float) -> None:
    """A closing verdict: its item's live alerts of that family are closed (acked, `closed` recorded)."""
    for i in _family_items(idx, rec, family):
        alert_close(d, idx, i, why, now)


def _family_items(idx: dict[str, Any], rec: dict[str, Any], family: str) -> list[str]:
    match = _family_item_match(family, rec)
    return [i for i in alert_items(idx) if match(i)]


def alert_close(d: str, idx: dict[str, Any], item: str, why: str, now: float) -> bool:
    eid = alert_items(idx).pop(item, None)
    if not eid:
        return False
    p = alert_path(d, eid)
    closed = records.closed_record(read_record(p), why, now)
    if closed:
        write_json(p, closed)
    alert_ack(d, eid)
    return True


def _close_entry(d: str, idx: dict[str, Any], live: dict[str, str], e: dict[str, Any], why: str, now: float) -> None:
    """Close entry e: through its index item when it has one, else by writing its record closed and acking it."""
    if e["id"] in live:
        alert_close(d, idx, live[e["id"]], why, now)
        return
    write_json(alert_path(d, e["id"]), records.closed_copy(e, why, now))
    alert_ack(d, e["id"])


def alert_close_naming(pattern: re.Pattern[str], why: str, now: float, d: str | None = None) -> int:
    """Close every unread alert whose verdict matches `pattern` (a question answered after its red closed). Returns
    how many."""
    d = d or inbox_dir()
    with alert_lock(d):
        idx = alert_index(d, now)
        live = records.item_of_entry(alert_items(idx))
        matching = records.verdict_matching(pattern, records.unread(inbox_entries()))
        _close_entries(d, idx, live, matching, why, now)
        alert_index_save(d, idx)
    return len(matching)


def _close_entries(d: str, idx: dict[str, Any], live: dict[str, str], entries: list[dict[str, Any]], why: str, now: float) -> None:
    for e in entries:
        _close_entry(d, idx, live, e, why, now)


def _reconciled_at(d: str) -> float:
    """When the index was last reconciled (0 when never, or unreadable)."""
    idx = read_record(alert_index_path(d))
    return attempt(lambda: records.reconciled_of(idx or {}), 0, catch=(TypeError, ValueError))


class AlertReconcile:
    """ONE PASS over the alert index: each live alert's item probed, then closed, re-stamped or left; what it did, a line
    each. pass_memo: one read per pass of what several probes ask."""

    def __init__(self, d: str, store: RoutingStore, t: float, idx: dict[str, Any]) -> None:
        self.d, self.store, self.t, self.idx = d, store, t, idx
        self.pass_memo = {"probed": idx.get("probed") or {}}

    def run(self) -> list[str]:
        lines = [self.reconcile(item, eid) for item, eid in list(alert_items(self.idx).items())]
        return records.said(lines)

    def reconcile(self, item: str, eid: str) -> str | None:
        p = alert_path(self.d, eid)
        e = read_record(p)
        if alert_lapsed_now(self.d, e, eid, self.t):
            self.idx["items"].pop(item, None)
            return None
        probed = self.probe(item, e or {})
        return self.apply(p, e or {}, eid, item, *(probed or (None, None)))

    def probe(self, item: str, e: dict[str, Any]) -> Probed | None:
        """The item's probe answer; None when it cannot tell now."""
        try:
            return alert_probe(self.store, item, e, self.t, self.pass_memo)
        except Exception as ex:  # cannot tell now: it stays as it is
            print_error(f"alerts: {item}: {str(ex)[:120]}")
            return None

    def apply(self, p: str, e: dict[str, Any], eid: str, item: str, why: str | None, aud: str | None) -> str | None:
        """Close the item when its probe says why; else re-stamp the alert when its audience changed."""
        if why:
            alert_close(self.d, self.idx, item, why, self.t)
            return f"closed {item}: {why}"
        return self.restamp_changed(p, e, eid, item, records.changed_audience(e, aud))

    def restamp_changed(self, p: str, e: dict[str, Any], eid: str, item: str, aud: str | None) -> str | None:
        """Re-stamp the alert with its new audience, when it has one."""
        return self.restamp(p, e, eid, item, aud) if aud else None

    def restamp(self, p: str, e: dict[str, Any], eid: str, item: str, aud: str) -> str:
        """The alert's audience changed: re-stamped, and surfaced again when it became the owner's."""
        write_json(p, records.restamped(e, aud))
        if aud == "owner":
            alert_unack(self.d, eid)
        return f"{item}: now the {aud}'s"


def reconcile_alerts(store: RoutingStore, force: bool = False) -> list[str]:
    """The processor's pass: every live alert's item probed -- cleared: closed (acked, `closed` recorded); its audience
    changed (a red nobody holds became the owner's; a self-healing condition outlived its bound): re-stamped, surfaced
    again when it became the owner's. Returns what it did."""
    d = inbox_dir()
    t = store.clock()
    if not _reconcile_due(force, t, _reconciled_at(d)):
        return []
    with alert_lock(d):
        return _reconcile_locked(d, store, t)


def _reconcile_due(force: bool, t: float, last: float) -> bool:
    """Forced, or the reconcile interval has passed since `last`."""
    return force or t - last >= knob_alert_reconcile()


def _reconcile_locked(d: str, store: RoutingStore, t: float) -> list[str]:
    """The reconcile pass under alert_lock: what it said; the index saved with its time and the probes still open."""
    idx = alert_index(d, t)
    reconcile = AlertReconcile(d, store, t, idx)
    out = reconcile.run()
    idx["reconciled_at"] = t
    idx["probed"] = records.probes_of_open_items(reconcile.pass_memo["probed"], alert_items(idx))
    alert_index_save(d, idx)
    return out


