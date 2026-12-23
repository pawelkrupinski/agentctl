# agentctl, part `culpritfix`: a confirmed culprit's remedy: the lander tier, its revert landed as the gate's fix and its re-land
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.lander import blame_change_name, blame_decision, lander_name
from agentctl.redrecord import red_what
from agentctl.fixerdispatchlog import dispatch_log, red_dispatch_log
from agentctl.culpritrevert import blame_culprit, blame_revert
from agentctl.landerrevival import lander_revive
from agentctl.landerfallback import note_lander_tried, lander_fallback
from agentctl.culpritrevert import blame_reland
from agentctl.ports import InboxSink, ItemStore
from agentctl.statemachines import StaleVersion


def _revert_line(pic: Any, g: Any, who: Any, rv: Any, u: Any) -> Any:
    line = (f"RED REVERT: {red_what(pic)}: {blame_change_name(g)} ({', '.join(c[:10] for c in g['commits'][:5])}), "
            f"landed by {lander_name(g.get('lander')) if who == 'lander' else 'the owner, by hand'}: {rv['msg']}")
    if who == "owner" and rv.get("ok"):
        line += (" -- OWNER: it was yours (no agent session landed it); re-apply it with a fix once you know why "
                 f"(`git revert <the revert>`), see `~/bin/agentctl ci-why {u['run'].get('databaseId')}`")
    return line


def _announce_revert(store: Any, off: Any, took: Any, u: Any, line: Any, quiet: Any, now: float, *, inbox: InboxSink) -> Any:
    inbox.write("red", line, [line], [], 0 if quiet else 1)
    dispatch_log(u, line, now)
    store.note(off["lease"], took["epoch"], took["secret"], line[:300])


def lander_spawn(store: ItemStore, o_r: str, repo: str, off: dict[str, Any], took: dict[str, Any], u: dict[str, Any], now: float, *,
                 inbox: InboxSink) -> tuple[bool, str]:
    """Tier `lander` (the decision rule's determined culprit), under the taken lease: the culprit reverted, then its
    lander revived; an owner's change (no session): reverted and the owner told. Whatever cannot be done falls back to
    a fresh fixer under the same lease, briefed with the change (never a loop). (ok, message)."""
    pic = off["picture"]
    b: dict[str, Any] = dict(pic.get("blame") or {})
    it_id = off["item"].split(":", 1)[1]
    g = blame_culprit(b)
    who, _why = blame_decision(b)
    rv = b.get("revert") or blame_revert(o_r, repo, u, b, now)
    b["revert"] = rv
    line = _revert_line(pic, g, who, rv, u)
    _announce_revert(store, off, took, u, line, bool(rv.get("ok")) and who != "owner", now, inbox=inbox)
    note_lander_tried(store, it_id, b)
    if who == "owner" and rv.get("ok"):
        return True, line  # nobody to revive: the lease lapses by its TTL, the revert's Fixes-Red holds the red meanwhile
    if who == "lander" and (rv.get("ok") or rv.get("conflict")):  # a revert that conflicts: it fixes forward instead
        return lander_revive(store, o_r, repo, off, took, u, b, inbox, now)
    b["revive_failed"] = "its revert did not land" if not rv.get("ok") else "an owner's change"
    return lander_fallback(store, o_r, repo, off, took, u, b, f"revert failed ({rv['msg'][:120]})", now, inbox=inbox)


RELAND_CLAIMED = {"ok": False, "msg": "reland claimed, not finished"}  # truthy: a claimed reland is never made twice


def _claim_reland(store: ItemStore, it_: dict[str, Any], b: dict[str, Any]) -> bool:
    """CLAIM before relanding: the claim is a compare-and-set, so a writer that moved the red first (or a second dispatcher)
    makes this one stand down (the next tick reads the red again) and a conflict never leaves an unrecorded reland to be made again."""
    try:
        store.update_item("red", it_["id"], it_["version"], {"blame": dict(b, reland=RELAND_CLAIMED)})
    except StaleVersion:
        return False
    return True


def _record_reland(store: ItemStore, it_: dict[str, Any], b: dict[str, Any], rl: dict[str, Any]) -> None:
    """The reland's result, merged onto the red as it is now (no version to conflict on)."""
    now = store.item("red", it_["id"]) or it_
    store.merge_item("red", it_["id"], {"blame": dict(now["data"].get("blame") or b, reland=rl)})


def reland_disproven(store: ItemStore, o_r: str, repo: str, off: dict[str, Any], *, inbox: InboxSink) -> dict[str, Any]:
    """The offered red's blame; when it is DISPROVEN (its revert refuted) and not relanded yet, the change relanded first
    -- whoever takes the red next, a fixer or its family's owner (2026-12-21: Main #3949's refuted revert was never
    relanded because only a fixer of the red's own did it, and an owned family's red never starts one) -- recorded on
    the red, in the inbox and in reds/dispatch.log."""
    pic = off["picture"]
    it_ = store.item("red", off["item"].split(":", 1)[1])
    b = (it_["data"] if it_ else pic).get("blame") or {}  # the red's own, not the offer's picture: a waiting offer is
    if not (b.get("reland_due") and not b.get("reland")):  # passed every tick, and a reland is made once
        return b
    if it_ and not _claim_reland(store, it_, b):
        return b
    now = store.clock()
    rl = blame_reland(o_r, repo, pic, b, now)
    if it_:
        _record_reland(store, it_, b, rl)
    line = f"RED RELAND: {red_what(pic)}: blame DISPROVEN: {rl['msg']}"
    inbox.write("red", line, [line], [], 0 if rl.get("ok") else 1)
    red_dispatch_log(pic, line, now)
    return dict(b, reland=rl)
