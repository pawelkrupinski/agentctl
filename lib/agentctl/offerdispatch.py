# agentctl, part `offerdispatch`: the red dispatcher's queue pass: each open fixer offer handed to its family's owner, joined to its fixer, left waiting, or taken by a new fixer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import red_repo_clone, red_repo_of
from agentctl.fixerdispatchblock import cached_dispatch_blocker
from agentctl.ownerleases import family_owned
from agentctl.redunits import KIND_ORDER
from agentctl.repodispatchoff import repo_dispatch_off
from agentctl.redqueuefamily import red_queue_family
from agentctl.offerspawn import reland_first, spawn_offer
from agentctl.offerwaits import offer_undispatchable_why, offer_waits_why
from agentctl.offerfamily import join_family_fixer, offer_family_holder, offer_for_owner, offer_says
from agentctl.ports import InboxSink


def red_dispatcher(store: Any, o_r: str, repo: str | None, t: float, blocker_memo: dict[Any, Any], *, inbox: InboxSink) -> list[str]:
    """THE QUEUE (see ONE RED MODEL above): the open fixer offers, highest priority first; per queue family exactly one
    fixer -- a new red of a family at work joins its fixer, a family with none is dispatched once (its other open
    offers taken with it) while a slot is free and dispatch can run. An offer that cannot be taken says why (its
    escalation names it)."""
    acts: list[str] = []
    offs = store.offers("fixer")
    if not offs:
        return acts
    offs.sort(key=lambda o: (o["priority"], KIND_ORDER.get(o["picture"].get("kind"), 1), o["opened_at"]))
    blocker = cached_dispatch_blocker(blocker_memo, t)
    gone: set[str] = set()
    for off in offs:
        if off["id"] not in gone:
            dispatch_offer(store, o_r, repo, t, off, offs, gone, blocker, acts, inbox=inbox)
    return acts


def dispatch_offer(store: Any, o_r: str, repo: str | None, t: float, off: Any, offs: Any, gone: Any, blocker: Any, acts: Any, *, inbox: InboxSink) -> None:
    """One open offer: handed to its family's live owner, joined to its family's fixer, left waiting with its reason, or
    taken by a fixer of its own (the siblings of its family taken with it, into `gone`); what it did goes to `acts`."""
    pic = off["picture"]
    if repo_dispatch_off(store, red_repo_of(pic)):  # its repo's dispatch is off (the owner's): never dispatched
        store.offer_reason(off["id"], f"dispatch off for {red_repo_of(pic)} (owner)")
        return
    # ANOTHER WATCHED REPO'S RED: its fixer works in that repo's clone on this machine (red-repos.json `clone`)
    po = pic.get("repo") or o_r
    prepo = repo if po == o_r else red_repo_clone(po)
    pic = reland_first(store, off, po, prepo, inbox=inbox)
    fam = red_queue_family(pic)
    owned = family_owned(fam) and off["tier"] not in ("revert", "author", "lander", "blame")
    if owned and offer_for_owner(store, off, pic, fam, t, acts):
        return
    holder, item = offer_family_holder(store, off, fam, t)
    if holder:
        join_family_fixer(store, off, pic, fam, holder, t, acts)
        return
    why = offer_waits_why(store, t, off, pic, item, blocker)
    if why:
        offer_says(store, off, why)
        return
    why = offer_undispatchable_why(po, prepo, po != o_r)
    if why:
        offer_says(store, off, why)
        return
    spawn_offer(store, off, offs, gone, acts, pic, fam, owned, po, prepo, inbox=inbox)


