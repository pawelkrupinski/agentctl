# agentctl, part `redblocklease`: the block lease a red waits behind: acquired, or joined when a block already holds the red
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.leases import block_lease, lease_meta
from agentctl.redblock import BLOCK_TTL


def join_block(store: Any, lname: str, row: dict[str, Any], keys: list[str]) -> None:
    """The reds' keys added to a live block lease's."""
    store.set_meta(lname, row["epoch"], row["secret"], {"keys": sorted(set(lease_meta(row).get("keys") or []) | set(keys))})


def block_taken(store: Any, it: dict[str, Any], lname: str, got: dict[str, Any], key: str) -> None:
    """Red `it`'s block lease `lname` was asked for (`got`): a block already holding the red stands and the red joins its keys; the red's open offer closed as blocked."""
    if "held" in got:  # somebody's block already holds the red: it stands, the red joins it
        join_block(store, lname, store.get(lname), [key])
    store.close_offer(f"red:{it['id']}", "blocked")


def acquire_block(store: Any, it: dict[str, Any], key: str, holder: str, max_hold: float, progress: str,
                  meta: dict[str, Any]) -> str:
    """Take red `it`'s block lease (key's) for `holder` with `meta`, and close the red's open offer as blocked; the
    lease's name."""
    lname = block_lease(key)
    block_taken(store, it, lname, store.acquire(lname, holder, BLOCK_TTL, max_hold, progress=progress, meta=meta), key)
    return lname
