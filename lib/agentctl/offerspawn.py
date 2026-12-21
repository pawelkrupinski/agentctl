# agentctl, part `offerspawn`: taking an offer for a fixer of its own: its lease, its family's siblings, the session started
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.owners import OWNER_MAX, OWNER_TTL
from agentctl.ownerleases import owner_holder
from agentctl.red import RED_FIXER_MAX, RED_FIXER_TTL
from agentctl.redqueuefamily import red_queue_family
from agentctl.reddispatch import red_dispatch_meta
from agentctl.redspawn import red_spawn
from agentctl.owner import owner_spawn
from agentctl.culpritfix import reland_disproven
from agentctl.ports import InboxSink


def reland_first(store: Any, off: dict[str, Any], o_r: str, repo: str | None, *, inbox: InboxSink) -> dict[str, Any]:
    """A DISPROVEN BLAME UNDOES ITSELF before anyone takes the red, whoever that is -- a fixer of its own, its family's
    live owner or its family's fixer (culpritfix.reland_disproven): the offer's picture, with the red's blame as it now
    is. No clone of the red's repo here: the picture as it was."""
    if repo:
        off["picture"] = dict(off["picture"], blame=reland_disproven(store, o_r, repo, off, inbox=inbox))
    return off["picture"]


def spawn_offer(store: Any, off: Any, offs: Any, gone: Any, acts: Any, pic: Any, fam: str, owned: bool, po: str, prepo: Any, *, inbox: InboxSink) -> None:
    """Take the offer for a fixer of its own (an owner's turn for an owned family), the open offers of its family with it,
    and start the session; a start that failed releases every lease it took."""
    num = (pic.get("run") or {}).get("number")
    holder_id, ttl, max_ = offer_lease_terms(pic, fam, owned)
    meta = red_dispatch_meta(pic, fam, owned, off, num)
    took = store.take(off["id"], holder_id, ttl, max_, meta=meta)
    if not took or "held" in took or "gone" in took:
        return
    extra = []
    if off["tier"] not in ("revert", "resume", "lander"):
        extra = take_family_siblings(store, off, offs, gone, fam, (holder_id, ttl, max_, meta))
    if owned:
        ok, msg = owner_spawn(store, po, prepo, fam, off, took, extra, inbox=inbox)
    else:
        ok, msg = red_spawn(store, po, prepo, off, took, extra, inbox=inbox)
    if not ok:
        for x in [{"name": off["lease"], **took}] + extra:
            store.release(x["name"], x["epoch"], x["secret"], outcome=f"NOT STARTED: {str(msg)[:200]}")
    acts.append(msg)


def offer_lease_terms(pic: Any, fam: str, owned: bool) -> tuple[str, float, float]:
    """(the holder, ttl and max hold) a fixer's lease is taken with: the family owner's, or a fixer of this red's own."""
    if owned:
        return owner_holder(fam), OWNER_TTL, OWNER_MAX
    return f"laptop:fixer:red-{pic['key']}-{int(pic.get('attempts') or 0) + 1}", RED_FIXER_TTL, RED_FIXER_MAX


def take_family_siblings(store: Any, off: Any, offs: Any, gone: Any, fam: str, taking: Any) -> list[dict[str, Any]]:
    """The leases of the family's other open offers, taken for the same fixer (`taking`: holder, ttl, max, meta)."""
    holder_id, ttl, max_, meta = taking
    extra = []
    for sib in family_siblings(offs, off, gone, fam):
        st_ = store.take(sib["id"], holder_id, ttl, max_, meta=meta)
        if st_ and "epoch" in st_:
            extra.append({"name": sib["lease"], "epoch": st_["epoch"], "secret": st_["secret"], "picture": sib["picture"]})
            gone.add(sib["id"])
    return extra


def family_siblings(offs: Any, off: Any, gone: Any, fam: str) -> list[dict[str, Any]]:
    """The other open offers of the family that a fixer started for `off` takes with it."""
    return [sib for sib in offs
            if sib["id"] != off["id"] and sib["id"] not in gone
            and sib["tier"] not in ("author", "revert", "resume", "lander", "blame")
            and red_queue_family(sib["picture"]) == fam]
