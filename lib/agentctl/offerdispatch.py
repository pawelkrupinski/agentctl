# agentctl, part `offerdispatch`: the red dispatcher's queue pass: each open fixer offer handed to its family's owner, joined to its fixer, left waiting, or taken by a new fixer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.procs import socket_host
from agentctl.repos import red_repo_clone, red_repo_of
from agentctl.fixerdispatchblock import cached_dispatch_blocker
from agentctl.leases import LeaseKinds, lease_meta
from agentctl.owners import OWNER_MAX, OWNER_TTL, owner_alive, owner_lease
from agentctl.ownerleases import family_owned, owner_hand, owner_holder
from agentctl.red import RED_CLAIM_MAX, RED_CLAIM_TTL, RED_FIXER_MAX, RED_FIXER_TTL
from agentctl.redoffer import red_family_tell
from agentctl.redunits import KIND_ORDER
from agentctl.repodispatchoff import repo_dispatch_off
from agentctl.redqueuefamily import red_queue_family
from agentctl.reddispatch import red_family_holder
from agentctl.ownerheartbeat import owner_still_ending
from agentctl.offerspawn import spawn_offer
from agentctl.offerwaits import offer_undispatchable_why, offer_waits_why


def red_dispatcher(store: Any, o_r: str, repo: str, t: float, blocker_memo: dict[Any, Any]) -> list[str]:
    """THE QUEUE (see ONE RED MODEL above): the open fixer offers, highest priority first; per queue family exactly one
    fixer -- a new red of a family at work joins its fixer, a family with none is dispatched once (its other open
    offers taken with it) while a slot is free and dispatch can run. An offer that cannot be taken says why (its
    escalation names it)."""
    acts: list[str] = []
    offs = store.offers("fixer")
    if not offs:
        return acts
    offs.sort(key=lambda o: (o["priority"], KIND_ORDER.get(o["picture"].get("kind"), 1), o["opened_at"]))
    blocker = cached_dispatch_blocker(blocker_memo)
    gone: set[str] = set()
    for off in offs:
        if off["id"] not in gone:
            dispatch_offer(store, o_r, repo, t, off, offs, gone, blocker, acts)
    return acts


def dispatch_offer(store: Any, o_r: str, repo: str, t: float, off: Any, offs: Any, gone: Any, blocker: Any, acts: Any) -> None:
    """One open offer: handed to its family's live owner, joined to its family's fixer, left waiting with its reason, or
    taken by a fixer of its own (the siblings of its family taken with it, into `gone`); what it did goes to `acts`."""
    pic = off["picture"]
    if repo_dispatch_off(store, red_repo_of(pic)):  # its repo's dispatch is off (the owner's): never dispatched
        store.offer_reason(off["id"], f"dispatch off for {red_repo_of(pic)} (owner)")
        return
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
    # ANOTHER WATCHED REPO'S RED: its fixer works in that repo's clone on this machine (red-repos.json `clone`)
    po = pic.get("repo") or o_r
    prepo = repo if po == o_r else red_repo_clone(po)
    why = offer_undispatchable_why(po, prepo, po != o_r)
    if why:
        offer_says(store, off, why)
        return
    spawn_offer(store, off, offs, gone, acts, pic, fam, owned, po, prepo)


def offer_for_owner(store: Any, off: Any, pic: Any, fam: str, t: float, acts: Any) -> bool:
    """True when the offer of an owned family is the owner's: handed to its live owner, or left waiting while the last
    wrapper (orphaned, revoked) is still ending -- the next starts after it."""
    live = owner_alive(store, fam, t)
    if live:
        hand_to_owner(store, off, pic, fam, live, acts)
        return True
    ending = owner_still_ending(store, fam, t)
    if ending:
        offer_says(store, off, ending)
    return bool(ending)


def offer_family_holder(store: Any, off: Any, fam: str, t: float) -> tuple[Any, dict[str, Any]]:
    """(the family's fixer or claim this offer joins, the red's item): None when it has none at work, the offer's own
    lease is it, or the red was released from it for no progress (red_joined_idle: a fixer of its own, never back)."""
    holder = red_family_holder(store, fam, t) if off["tier"] not in ("revert", "lander", "blame") else None
    item = store.item("red", off["item"].split(":", 1)[1]) or {"data": {}}
    if holder and holder["holder"] in (item["data"].get("family_released") or []):
        holder = None
    return (holder if holder and holder["name"] != off["lease"] else None), item


def offer_says(store: Any, off: Any, why: str) -> None:
    """The reason an offer waits, written on it when it changed (its escalation names it)."""
    if why != off.get("reason"):
        store.offer_reason(off["id"], why)


def hand_to_owner(store: Any, off: Any, pic: Any, fam: str, live: Any, acts: Any) -> None:
    """THE FAMILY'S OWNER IS ALIVE: the red is its next turn -- its lease taken for the owner and handed over."""
    took = store.take(off["id"], owner_holder(fam), OWNER_TTL, OWNER_MAX,
                      meta={"kind": "owned", "family": fam, "owner": owner_lease(fam), "host": socket_host(),
                            "worktree": lease_meta(live).get("worktree"), "gate": bool(pic.get("gate"))})
    if took and "epoch" in took:
        owner_hand(fam, off["lease"], took)
        red_family_tell(live, pic, fam)
        acts.append(f"{pic.get('workflow')} #{(pic.get('run') or {}).get('number')}: red {pic['key']} handed "
                    f"to its family {fam}'s owner")


def join_family_fixer(store: Any, off: Any, pic: Any, fam: str, holder: Any, t: float, acts: Any) -> None:
    """ONE FIXER PER FAMILY: a new red of a family whose fixer is at work is that fixer's -- under its lease; an owned
    family's too while its owner is not running (never a second session beside a live holder). A claim's red is a claim
    of the same worktree (renewed by its activity, red_renew_holders), a fixer's a sibling; the holder's note is about
    its own red, never the joined one's."""
    claim = LeaseKinds.is_claim(holder)
    took = store.take(off["id"], holder["holder"], *((RED_CLAIM_TTL, RED_CLAIM_MAX) if claim else
                                                     (RED_FIXER_TTL, RED_FIXER_MAX)),
                      meta={**lease_meta(holder), "family": fam, "outcome": None, "note": None, "notes": None,
                            "gate": bool(pic.get("gate")), "joined_at": t, "progressed": None,
                            **({} if claim else {"kind": "sibling", "primary": holder["name"]})})
    if took and "epoch" in took:
        red_family_tell(holder, pic, fam)
        acts.append(f"{pic.get('workflow')} #{(pic.get('run') or {}).get('number')}: red {pic['key']} joined "
                    f"its family {fam}'s fixer {holder['holder']}")


