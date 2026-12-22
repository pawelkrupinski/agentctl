# agentctl, part `batchround`: one run of the batch executor on its tree: the batch's item, members, tip and base, the moves the stages make
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Optional
from agentctl.waitingdir import ChangeRecords
from agentctl.machine import MachineProbe
from agentctl.batchitem import batch_move, batch_row
from agentctl.ports import Item, ItemStore, LeaseSet, RunsReader, TimeSource
from agentctl.batchrecord import Attempts, record_attempts


def red_prechecked(d: str, st: ItemStore, it: Item, members: list[dict[str, Any]], tip: str | None, base: str, how: str, failed: list[str] | None = None) -> None:
    """A red pre-check passed for members (the whole batch, or the prefix before a culprit; none: nothing passed): the
    verdict kept on the batch and on each member, the batch blocked by the red again. failed: the main and members it
    failed for as they are (not pre-checked again until either changes)."""
    for e in members:
        e.update(prechecked=it["id"], checked_base=base)
        ChangeRecords(st, d).save(e)
    pre = {"members": [e["id"] for e in members], "base": base, "tip": tip} if members else None
    batch_move(st, it, "blocked-red", {"prechecked": pre, "precheck_failed": failed}, cause="gate-red",
               text=f"batch {it['id']}: {how}" + (f": pre-checked {len(members)} change(s) as one at {tip[:10]}"
                                                   if members and tip else ""))


class BatchRound:
    """One run of the batch executor on its tree: the batch's item (read again after each step that may have moved it),
    its members and the tip, base and depth it checks. The stages (BatchCheckStage, BatchBisect) move it on."""

    def __init__(self, repo: str, bid: str, clock: TimeSource, st: ItemStore, d: str, tree: str, it: Item,
                 members: list[dict[str, Any]], *, machine: MachineProbe, ci_runs: RunsReader, leases: LeaseSet):
        self.machine, self.ci_runs, self.leases = machine, ci_runs, leases
        self.repo, self.bid, self.clock, self.st, self.d, self.tree = repo, bid, clock, st, d, tree
        self.it, self.members = it, members
        data = it["data"]
        self.base, self.tip = data["base"], data["tip"]
        self.depth = data.get("depth") or "fast"
        self.runs = dict(data.get("runs") or {})
        self.range_base = data.get("range_base")


    def reread(self) -> None:
        self.it = batch_row(self.st, self.bid)

    def record(self, update: Callable[[Attempts], Attempts]) -> None:
        """This batch's recorded attempts changed by update (batchrecord)."""
        record_attempts(self.st, self.bid, update)
        self.reread()  # recording bumps the item's version

    def move(self, state: str, data: dict[str, Any] | None = None, text: Optional[str] = None, severity: Optional[str] = None) -> None:
        self.it = batch_move(self.st, self.it, state, data, text=text, severity=severity)

    def prechecked(self, members: list[dict[str, Any]], tip: Optional[str], how: str, failed: list[str] | None = None) -> int:
        red_prechecked(self.d, self.st, self.it, members, tip, self.base, how, failed=failed)
        return 0

    def everyone(self) -> list[str]:
        return [self.base] + [e["id"] for e in self.members]

    def before(self, culprit: int) -> tuple[list[dict[str, Any]], Optional[str]]:
        """The members before the culprit and the tip they end at."""
        return self.members[:culprit], self.members[culprit - 1]["tip"] if culprit else None
