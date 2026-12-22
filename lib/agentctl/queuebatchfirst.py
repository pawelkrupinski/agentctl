# agentctl, part `queuebatchfirst`: the batch goes first: the open batch solo changes wait for, a free check tree, the line said once for a change held behind it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Collection
from agentctl.ports import Item, ItemStore, LeaseSet, QueueStore
from agentctl.waitingdir import ChangeRecords
from agentctl.batchitem import current_batch
from agentctl.queueslots import check_tree_slot


DEEP_BATCHES = ("full", "verify")  # the depths whose members are queue entries of their own: backlog and push batches


def check_tree_slot_free(st: QueueStore, repo: str, d: str, *, leases: LeaseSet) -> bool:
    """Whether a check tree is free now (its lease taken and given back at once)."""
    slot = check_tree_slot(st, repo, d, leases=leases)
    if slot:
        slot[1].release()
    return bool(slot)


# THE BATCH GOES FIRST (2026-10-30). Batch #4 (the flips and filmweb changes) passed its 45-min check at 14:34Z, but a
# solo change (identity-solid) had pushed at 14:05Z, so its push found main moved and assembled it again; and the moment
# its executor freed check tree 3 the change tick (it runs before the batch tick) started a change's check in it, so
# the batch could neither push from its tree nor, assembling, get any tree: it waited behind every solo change, for
# ever. Now, while the batch is open with changes waiting, a checked change does not push (assembling, checking,
# bisecting, pushing: a push moves main under it) and no new change check takes a tree while the batch needs one
# (assembling, pushing). Its deadlines bound the wait: a held or blocked-red batch lets solo changes go.
BATCH_FIRST = ("assembling", "checking", "bisecting", "pushing")


def batch_goes_first(st: ItemStore, d: str, states: Collection[str] = BATCH_FIRST) -> Item | None:
    """The open batch, when solo changes wait for it (its state in `states`, changes waiting in it or a backlog batch),
    else None."""
    it = current_batch(st, d)
    if it and (it.get("data") or {}).get("depth") == "red":  # a red pre-check holds nothing: what lands on red moves
        return None  # main under it, and it pre-checks again (THE BATCH IS THE MECHANISM)
    backlog = it and (it.get("data") or {}).get("depth") in DEEP_BATCHES
    return it if it and it["state"] in states and (backlog or ChangeRecords(st, d).waiting()) else None


def behind_batch(e: dict[str, Any], it: Item, what: str, said: dict[tuple[str, str], str]) -> list[str]:
    """The tick's line for a change held behind the batch: once per change, batch and kind."""
    k = (e["id"], what)
    if said.get(k) == it["id"]:
        return []
    said[k] = it["id"]
    return [f"{e['id']}: its {what} waits for batch {it['id']} ({it['state']})"]
