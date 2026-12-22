# agentctl, part `batchassemble`: a batch assembled in a check tree: kept on its pre-check, left alone, or its checking started
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, NamedTuple
from agentctl.core import git, remote
from agentctl.batchitem import batch_move
from agentctl.queueslots import check_tree, check_tree_slot
from agentctl.queuebatchfirst import DEEP_BATCHES
from agentctl.batchrounds import batch_round_depth, union_base
from agentctl.batchtree import assemble
from agentctl.batchplan import BatchTick
from agentctl.batchassembled import batch_assembled
from agentctl.ports import LeaseSet


class Assembled(NamedTuple):
    """A batch's members assembled in check tree `i` on `base`: the tree, what was kept, its tip, and the round it gets."""
    i: Any
    tree: str
    base: str
    kept: list[dict[str, Any]]
    tips: dict[str, Any]
    depth: str
    full: bool
    full_round: str
    tip: str
    range_base: str | None


def batch_assemble(tick: BatchTick, *, leases: LeaseSet) -> list[str]:
    """The assembling batch: blocked by the red gate, emptied, or assembled in a free check tree and sent to be checked
    (or, with its red pre-check kept, straight to its push)."""
    it, st, d, repo = tick.it, tick.st, tick.d, tick.repo
    if tick.reds and not tick.ready:
        batch_move(st, it, "blocked-red", cause="gate-red")
        return [f"batch {it['id']}: blocked by the red gate"
                + (" (its fix waits for green: a production commit names no red)" if tick.fix_waits else "")]
    if not tick.ready:
        if not tick.waiting:
            batch_move(st, it, "landed", {"members": []}, text=f"batch {it['id']}: nothing left to land")
        return []
    slot = check_tree_slot(st, repo, d, leases=leases)
    if not slot:
        return [f"batch {it['id']}: waiting for a check tree"]
    return batch_assembled(tick, assemble_in_tree(tick, slot))


def assemble_in_tree(tick: BatchTick, slot: Any) -> Assembled:
    """The batch's members assembled on main in the check tree the slot holds (the slot given back)."""
    i, h = slot
    full = tick.depth in DEEP_BATCHES
    tips = {e["id"]: e.get("tip") for e in tick.ready}
    try:
        git(tick.repo, "fetch", "--quiet", remote(), "main", check=False)
        base = git(tick.repo, "rev-parse", f"{remote()}/main").strip()
        tree = check_tree(tick.repo, i, base)
        kept = assemble(tick.st, tick.repo, tick.d, tree, tick.ready, base, alone=full, autoresolve=full)
        depth, full_round = batch_round_depth(tree, kept, base, tick.depth)
        tip = git(tree, "rev-parse", "HEAD").strip()
        range_base = union_base(tree, kept, base) if depth == "verify" else None
    finally:
        h.release()
    return Assembled(i, tree, base, kept, tips, depth, full, full_round, tip, range_base)


