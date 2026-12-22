# agentctl, part `redunblock`: the block nobody can see clear: a BLOCKED ON OWNER verdict no lease holds, shown with its age, and `red unblock` striking it or ending the block lease
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at, iso_epoch
from agentctl.procs import safe_cwd
from agentctl.agewords import fmt_age
from agentctl.ports import Item, RedStore, RunsReader
from agentctl.worktrees import claimant
from agentctl.redrecord import red_stored, red_what
from agentctl.leases import lease_meta, red_block_of
from agentctl.redtargets import red_targets


# A BLOCK NOBODY CAN SEE CLEAR (2026-11-07: Verify scrape recording #14's reds read "BLOCKED ON OWNER: ... re-pin movies
# runner scheduler to 362196b15a" hours after the owner had re-pinned, and past it -- ci-runner ran a later scheduler).
# That block was a turn's VERDICT, not a block lease: no probe could clear it, so it stayed the red's last word. A
# verdict with no live block now reads with its age and how to strike it (block_verdict_note), and `red unblock` strikes
# it -- or ends a live block lease (RELEASED: its reds go on at the next tick, re-offered, never escalated) -- leaving
# the reason in the red's history.
def red_blocked_verdict(d: dict[str, Any]) -> dict[str, Any] | None:
    """The red's last word when it is a BLOCKED ON OWNER verdict (its history's newest entry), else None."""
    last = (d.get("history") or [{}])[-1]
    return last if str(last.get("outcome") or "").startswith("BLOCKED ON OWNER") else None


def block_verdict_note(it: Item, t: float, store: RedStore) -> str | None:
    """A BLOCKED ON OWNER verdict that no live block lease holds, shown as what it is: an old word, its age, and how to
    strike it; None when the red's last word is no such verdict or a block holds it."""
    d = it["data"]
    last = red_blocked_verdict(d)
    if not last or red_block_of(it, store):
        return None
    at = iso_epoch(last.get("at"))
    age = t - at if at is not None else None
    said = f"said {fmt_age(age)} ago" if age is not None else f"said at {last.get('at')}"
    return (f"{str(last.get('outcome'))[:300]} -- {said}, no block holds it (no probe clears it): if it is done or "
            f"superseded, `agentctl red unblock {d.get('key')} --why \"<what changed>\"`")


def _unblock_one(store: RedStore, it: Item, who: str, why: str, t: float) -> str:
    """Unblock one red (see red_unblock); the line saying what was done."""
    d = it["data"]
    blk = red_block_of(it, store)
    if blk:
        row = store.get(blk["name"]) or {}
        keep = [k for k in lease_meta(row).get("keys") or [] if k != d.get("key")]
        if keep:  # an outage's ONE lease holding other reds too: only this red leaves it
            store.set_meta(row["name"], row["epoch"], row["secret"], {"keys": keep})
        else:
            store.revoke(row["name"], f"RELEASED: unblocked by {who}: {why}")
    elif not red_blocked_verdict(d):
        return f"{red_what(d)} ({d.get('key')}): not blocked on the owner -- left as it is"
    cur = red_stored(store, it["id"])
    h = {"at": iso_at(t), "holder": who, "outcome": f"UNBLOCKED: {why}"}
    store.update_item("red", it["id"], cur["version"], {"history": (cur["data"].get("history") or []) + [h]})
    return (f"unblocked {red_what(d)} ({d.get('key')})" + (f": ended {blk['name']}" if blk else
                                                         ": its BLOCKED ON OWNER verdict struck") + f" -- {why}")


def red_unblock(store: RedStore, o_r: str, target: str, why: str, who: str | None = None, *, runs: RunsReader) -> tuple[int, list[str]]:
    """(rc, lines) of `red unblock`: the reds a target names are no longer the owner's -- a live block lease holding
    them is ended (RELEASED: the tick offers them again, never escalated) and an UNBLOCKED entry ends their history, so a
    stale BLOCKED ON OWNER verdict is no longer their last word."""
    if not str(why or "").strip():
        return 2, ["NOT UNBLOCKED: --why \"<what changed>\" (the owner did it, it is superseded by ...)"]
    items = red_targets(store, o_r, target, create=False, runs=runs)
    if not items:
        return 1, [f"NOT UNBLOCKED: #{target} names no open red"]
    who = who or claimant(safe_cwd())
    t = store.clock()
    return 0, [_unblock_one(store, it, who, why, t) for it in items]
