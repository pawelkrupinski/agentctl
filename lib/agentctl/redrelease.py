# agentctl, part `redrelease`: red release: the lease let go, an owner's block lifted
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import RunsReader
from agentctl.worktrees import claimant
from agentctl.redrecord import lease_is_live, red_lease, red_what
from agentctl.leases import lease_meta, red_block_of
from agentctl.redtargets import red_targets


def _lift_owner_block(store: Any, it: dict[str, Any], blk: dict[str, Any], me: str) -> str:
    """THE OWNER LIFTS A BLOCK OF THE HARNESS'S OR A DECISION: the red is offered again at the next tick."""
    keys = [k for k in blk["meta"].get("keys") or [] if k != it["data"]["key"]]
    brow = store.get(blk["name"])
    if keys:  # the block holds other reds too: only this one leaves it
        store.set_meta(blk["name"], brow["epoch"], brow["secret"], {"keys": keys})
    else:
        store.revoke(blk["name"], f"RELEASED by {me}: offered again")
    return f"lifted the owner block of {red_what(it['data'])} ({blk['cause']}): offered again at the next tick"


def _release_one(store: Any, it: dict[str, Any], me: str, any_: bool) -> tuple[str | None, bool]:
    """(its line, whether the red is now free of a lease or block of the caller's reach)."""
    name = red_lease(it["data"]["key"])
    row = store.get(name)
    blk = red_block_of(it, store) if any_ and not lease_is_live(row, store.clock()) else None
    if blk and (blk["meta"].get("crash_loop") or blk["meta"].get("decision")):
        return _lift_owner_block(store, it, blk, me), True
    if not lease_is_live(row, store.clock()):
        return None, False
    if not any_ and lease_meta(row).get("who") != me:
        return f"{red_what(it['data'])} is held by {row['holder']}, not {me} (--any releases anyone's)", False
    store.revoke(name, f"RELEASED by {me}")
    return f"released {red_what(it['data'])} ({row['holder']})", True


def red_release(store: Any, o_r: Any, target: Any, any_: bool = False, *, runs: RunsReader) -> tuple[int, list[str]]:
    me = claimant()
    out: list[str] = []
    freed = False
    for it in red_targets(store, o_r, target, create=False, runs=runs):
        line, ok = _release_one(store, it, me, any_)
        out.extend([line] if line else [])
        freed = freed or ok
    return (0 if freed else 1), out or [f"red: no live lease on #{target}"]
