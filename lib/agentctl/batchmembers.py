# agentctl, part `batchmembers`: a backlog or push batch's members follow it: queued again when it no longer carries them, checked once it passed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.waitingdir import ChangeRecords, entry_final
from agentctl.queueslots import set_change
from agentctl.queue import VERIFY_MODE
from agentctl.ports import Item, ItemStore


# EVERY CHANGE IS A MEMBER (2026-11-20, the owner: "batching waiting changes ... structurally"): an identity change joins
# like any other -- before, it was always checked alone; for a few hours of 2026-11-20, one per batch. The batch's one
# full check runs the union of its members' areas, and G5's drift check (check_batch) of a tip holding more than one
# identity-model commit, with its split, tells which identity change moved takes.
BACKLOG_LIVE = ("checking", "bisecting", "pushing")  # a backlog (or push) batch's states that hold its members


def batch_kind(it: Item | None) -> str:
    """`backlog batch` or `push batch`: how the member events name a batch item (by its depth)."""
    return "push batch" if ((it or {}).get("data") or {}).get("depth") == "verify" else "backlog batch"


def backlog_reconcile(d: str, st: ItemStore) -> list[str]:
    """A backlog or push batch's members follow it: once it passed (pushing), each still `checking` is checked (a push
    batch's: verified, its own full check standing); a member it no longer carries (a prefix landing without it, the
    batch assembled again, held or gone) is queued again for the next batch (a push batch's: for its verify round, its
    full check kept). Returns what it did."""
    did: list[str] = []
    for e in ChangeRecords(st, d).every():
        bid = e.get("backlog_batch")
        if not bid or entry_final(e.get("status")):
            continue
        it = st.item("batch", bid)
        if it is not None and batch_carries(it, e):
            member_passes_with_batch(st, d, e, it)
        else:
            did.append(member_queued_again(st, d, e, it, bid))
    return did


def batch_carries(it: Item | None, e: dict[str, Any]) -> bool:
    """Whether the live batch item `it` (None: gone) still carries entry e among its members."""
    return bool(it) and it["state"] in BACKLOG_LIVE and e["id"] in ((it.get("data") or {}).get("members") or [])


def member_queued_again(st: ItemStore, d: str, e: dict[str, Any], it: Item | None, bid: str) -> str:
    """Entry e's batch no longer carries it: queued again for the next batch (a push that did not land is checked first);
    what it did, in words."""
    kind = batch_kind(it) if it else "batch"
    if e["status"] == "pushing":
        set_change(st, d, e, "checked", cause="batch", event={"text": f"{e['id']}: {kind} {bid}'s push did not land"})
    set_change(st, d, e, "queued", cause="batch", event={"text": f"{e['id']}: queued again: {kind} {bid} is "
                                              f"{it['state'] if it else 'gone'} without it"},
               backlog_batch=None, retry_after=0)
    return f"{e['id']}: queued again ({kind} {bid})"


def member_passes_with_batch(st: ItemStore, d: str, e: dict[str, Any], it: Item) -> None:
    """Member e of the live batch item `it`, once the batch is pushing: checked (a push batch's: verified on the batch's
    base with its own full check standing; a backlog batch's: its range check was the batch's)."""
    dd, bid = it.get("data") or {}, it["id"]
    if it["state"] != "pushing" or e["status"] != "checking":
        return
    if dd.get("depth") == "verify":
        set_change(st, d, e, "checked", cause="check-passed", event={"text": f"{e['id']}: verified {e['tip'][:10]} on {dd['base'][:10]} "
                                                   f"in push batch {bid} (fully checked on "
                                                   f"{(e.get('full_base') or '?')[:10]})"},
                   checked_base=dd["base"], checked_mode=VERIFY_MODE, checked_where=f"in push batch {bid}")
    else:
        set_change(st, d, e, "checked", cause="check-passed", event={"text": f"{e['id']}: checked in backlog batch {bid} ({e['tip'][:10]} "
                                                   f"on {dd['base'][:10]})"},
                   checked_base=dd["base"], full_base=dd["base"], full_tip=e["tip"], checked_mode="--range",
                   checked_where=f"in backlog batch {bid}")
