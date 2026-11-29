# agentctl, part `batchassembled`: an assembled batch's way on: its one member left alone, nothing kept, its red pre-check kept at green, or sent to be checked
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.waitingdir import ChangeRecords
from agentctl.batchitem import batch_move
from agentctl.batchrounds import green_batch_depth
from agentctl.batchplan import BatchTick
from agentctl.batchstarted import batch_checking_started, batch_kept_on_precheck, batch_left_alone
from agentctl.backlogselect import backlog_min


def batch_assembled(tick: BatchTick, asm: Any) -> list[str]:
    """The assembled batch: its one member left alone, nothing kept, its red pre-check kept at green, or sent to be checked."""
    it, d, kept = tick.it, tick.d, asm.kept
    if asm.full and len(kept) < backlog_min():  # one left: it is checked (a push batch's: pushed) alone, as any change
        return batch_left_alone(tick, asm)
    if not kept:
        if not ChangeRecords(tick.st, d).waiting():
            batch_move(tick.st, it, "landed", {"members": []}, text=f"batch {it['id']}: nothing left to land")
        return [f"batch {it['id']}: nothing kept"]
    if not asm.full:  # THE WAITING BATCH AT GREEN: pre-checked as one at red, its verdict kept, or checked as needed
        depth, why = green_batch_depth(asm.tree, it, kept, asm.base, asm.tip)
        if depth == "kept":
            return batch_kept_on_precheck(tick, asm, why)
        asm = asm._replace(depth=depth)
    return batch_checking_started(tick, asm)
