# agentctl, part `culpritfix`: a confirmed culprit's remedy: the lander tier, its revert landed as the gate's fix and its re-land
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.lander import blame_change_name, blame_decision, lander_name
from agentctl.redrecord import red_what
from agentctl.fixerdispatchlog import dispatch_log
from agentctl.culpritrevert import blame_culprit, blame_revert
from agentctl.landerrevival import lander_revive
from agentctl.landerfallback import _note_lander_tried, lander_fallback
from agentctl.culpritrevert import blame_reland
from agentctl.ports import InboxSink


def _revert_line(pic: Any, g: Any, who: Any, rv: Any, u: Any) -> Any:
    line = (f"RED REVERT: {red_what(pic)}: {blame_change_name(g)} ({', '.join(c[:10] for c in g['commits'][:5])}), "
            f"landed by {lander_name(g.get('lander')) if who == 'lander' else 'the owner, by hand'}: {rv['msg']}")
    if who == "owner" and rv.get("ok"):
        line += (" -- OWNER: it was yours (no agent session landed it); re-apply it with a fix once you know why "
                 f"(`git revert <the revert>`), see `~/bin/agentctl ci-why {u['run'].get('databaseId')}`")
    return line


def _announce_revert(store: Any, off: Any, took: Any, u: Any, line: Any, quiet: Any, *, inbox: InboxSink) -> Any:
    inbox.write("red", line, [line], [], 0 if quiet else 1)
    dispatch_log(u, line)
    store.note(off["lease"], took["epoch"], took["secret"], line[:300])


def lander_spawn(store, o_r, repo, off, took, u, *, inbox: InboxSink):
    """Tier `lander` (the decision rule's determined culprit), under the taken lease: the culprit reverted, then its
    lander revived; an owner's change (no session): reverted and the owner told. Whatever cannot be done falls back to
    a fresh fixer under the same lease, briefed with the change (never a loop). (ok, message)."""
    pic = off["picture"]
    b = dict(pic.get("blame") or {})
    num = u["run"].get("number")
    it_id = off["item"].split(":", 1)[1]
    g = blame_culprit(b)
    who, why = blame_decision(b)
    rv = b.get("revert") or blame_revert(o_r, repo, u, b)
    b["revert"] = rv
    line = _revert_line(pic, g, who, rv, u)
    _announce_revert(store, off, took, u, line, bool(rv.get("ok")) and who != "owner", inbox=inbox)
    _note_lander_tried(store, it_id, b)
    if who == "owner" and rv.get("ok"):
        return True, line  # nobody to revive: the lease lapses by its TTL, the revert's Fixes-Red holds the red meanwhile
    if who == "lander" and (rv.get("ok") or rv.get("conflict")):  # a revert that conflicts: it fixes forward instead
        return lander_revive(store, o_r, repo, off, took, u, b, inbox)
    b["revive_failed"] = "its revert did not land" if not rv.get("ok") else "an owner's change"
    return lander_fallback(store, o_r, repo, off, took, u, b, f"revert failed ({rv['msg'][:120]})", inbox=inbox)


def reland_before_fixer(store: Any, o_r: str, repo: str, off: dict[str, Any], u: dict[str, Any], *, inbox: InboxSink) -> dict[str, Any]:
    """The red's blame; when its revert was refuted, the change relanded first (recorded on the red and in the inbox)."""
    pic = off["picture"]
    b = pic.get("blame") or {}
    if not (b.get("reland_due") and not b.get("reland")):
        return b
    rl = blame_reland(o_r, repo, u, b)
    it_ = store.item("red", off["item"].split(":", 1)[1])
    if it_:
        store.update_item("red", it_["id"], it_["version"], {"blame": dict(b, reland=rl)})
    inbox.write("red", f"RED RELAND: {red_what(pic)}: {rl['msg']}", [], [], 0 if rl.get("ok") else 1)
    return dict(b, reland=rl)
