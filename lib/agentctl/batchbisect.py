# agentctl, part `batchbisect`: a failed batch check bisected, and what its culprit's judgement does to the batch
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import contextlib
from typing import Any
from agentctl.statemachines import StaleVersion, machine_state
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.batchitem import batch_fail, batch_move
from agentctl.queueslots import queue_verdict
from agentctl.waiting import tail_of
from agentctl.batchinfra import culprit_own_failure
from agentctl.batchround import BatchRound
from agentctl.batchrun import bisect
from agentctl.queuebatchfirst import DEEP_BATCHES


class BatchBisect:
    """The bisect of a failed batch check and what its culprit's judgement does: the culprit rejected or checked alone, the
    prefix before it pushed (or pre-checked), the rest joining the next batch."""

    def __init__(self, r: BatchRound) -> None:
        self.r = r

    def bisect_failed(self) -> int:
        data = self.r.it["data"]
        culprit, cout = bisect(self.r.repo, self.r.d, self.r.members, self.r.base, self.r.tree, self.r.clock, self.r.st, self.r.depth,
                               self.r.runs, data.get("failed_out"), range_base=self.r.range_base,
                               cls=data.get("cls") or "check", machine=self.r.ctx.machine)
        self.r.reread()
        if culprit is None and self.r.depth == "red":  # every prefix passed: no verdict, pre-checked again at the next change
            return self.r.prechecked([], None, "its red pre-check failed, then every prefix passed (flaky or infra)",
                                   failed=self.r.everyone())
        if culprit is None:
            batch_fail(self.r.st, self.r.d, self.r.it, "it failed, then every prefix passed on its own (flaky or infra)",
                       len(self.r.members))
            return 0
        return self.judge(culprit, cout)

    def own_failure(self, bad: dict[str, Any], cout: str) -> bool:
        return culprit_own_failure(self.r.st, self.r.repo, self.r.d, bad, self.r.base, cout, self.r.clock.time(), ctx=self.r.ctx)

    def judge(self, culprit: int, cout: str) -> int:
        bad = self.r.members[culprit]
        if self.r.depth == "red" and not self.own_failure(bad, cout):
            # failing only as main fails (the red itself, judged as a lone change's check is): no culprit; the prefix
            # before it pre-checked, the rest checked again at green (the fast check, as before)
            prefix, tip = self.r.before(culprit)
            return self.r.prechecked(prefix, tip, f"{bad['id']} on fail only where main fails too", failed=self.r.everyone())
        regenerated, resolved = bad.get("regenerated"), bad.get("autoresolved")
        alone = self.not_its_own(bad, cout)
        if alone:  # not shown to be its own: its own check judges it (a base red, a time cap, an infra failure)
            self.check_alone(bad, regenerated, resolved)
        else:
            # policy: batch-checks-failed
            queue_verdict(self.r.st, self.r.d, bad, "rejected", f"NOT LANDED: the checks failed with your change in the batch "
                          f"(entry {bad['id']})\n  {tail_of(cout)}", cout.splitlines()[-25:])
        what = ("checked alone" + (" (its auto-resolution failed the batch)" if alone and resolved else "")) \
            if alone else "rejected"
        return self.after_culprit(culprit, bad, what, 0 if alone else 1)

    def not_its_own(self, bad: dict[str, Any], cout: str) -> bool:
        """Whether a deep batch's culprit is not shown to be at fault. A member whose generated files the batch resolved
        (GENERATED FILES ARE NO OVERLAP, waiting.py) failing is the resolution's as much as its own: its own check, on
        main, judges it; and so is one whose source conflict the batch auto-resolved (A SOURCE CONFLICT IS RESOLVED IN
        THE BATCH): the resolution is the suspect -- named, and the member held behind the change it conflicts with,
        never rejected."""
        return self.r.depth in DEEP_BATCHES and (bool(bad.get("regenerated")) or bool(bad.get("autoresolved"))
                                               or not self.own_failure(bad, cout))

    def check_alone(self, bad: dict[str, Any], regenerated: Any, resolved: Any) -> None:
        """A culprit not shown to be at fault: held to its own check, the batch's auto-resolution named when it is the suspect."""
        bad["batch_alone"] = "resolve" if resolved else "regen" if regenerated else self.r.bid
        bad.pop("autoresolved", None)
        ChangeRecords(self.r.st, self.r.d).save(bad)
        said = (f"batch {self.r.bid}: {bad['id']}'s prefix fails, but not shown to be by its own fault"
                + (f" (its {', '.join(regenerated)} resolved in the batch)" if regenerated else "")
                + (f" -- the batch's AUTO-RESOLUTION of {', '.join(m['file'] for m in resolved)} is the culprit "
                   f"({'; '.join(h for m in resolved for h in m['hunks'])}): held behind the change it "
                   "conflicts with, as before" if resolved else "") + ": checked alone")
        wlog(self.r.d, said)
        if resolved:  # its author hears it (the batch says its auto-resolution failed)
            self.tell_author(bad, said)

    def tell_author(self, bad: dict[str, Any], said: str) -> None:
        cur = self.r.st.item("change", bad["id"])
        if cur and not machine_state("change", cur["state"]).terminal:
            with contextlib.suppress(StaleVersion):  # said in the log; the hold says the rest
                self.r.st.transition("change", bad["id"], cur["state"], cur["version"], event={
                    "text": said, "audience": {"worktree": bad.get("worktree")}, "severity": "info"})

    def after_culprit(self, culprit: int, bad: dict[str, Any], what: str, result: int) -> int:
        """What the batch does once its culprit is judged: the prefix before it lands (or is pre-checked), the rest joins the next batch."""
        prefix, tip = self.r.before(culprit)
        if self.r.depth == "red":  # the prefix before it pre-checked; the rest are pre-checked again at the next tick
            self.r.prechecked(prefix, tip, f"{bad['id']} {what}")
        elif culprit > 0:  # the prefix before it passed its own check: it lands now; the rest join the next batch
            batch_move(self.r.st, self.r.it, "pushing", {"members": [e["id"] for e in prefix], "tip": prefix[-1]["tip"],
                                                      "runs": self.r.runs},
                       text=f"batch {self.r.bid}: {bad['id']} {what}; the {culprit} change(s) before it land")
        else:
            batch_move(self.r.st, self.r.it, "assembling", text=f"batch {self.r.bid}: {bad['id']} {what}")
        return result
