# agentctl, part `batchcheckstage`: the check of a batch's tip: an infra failure checked again, a stall held, a pass pushed after its drift check
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.waitingdir import wlog
from agentctl.batchitem import batch_move
from agentctl.batchinfra import BATCH_INFRA_RETRIES, batch_infra_failure
from agentctl.batchdrift import batch_drift_check
from agentctl.batchdriftsplit import batch_drift_split
from agentctl.batchround import BatchRound
from agentctl.batchrun import batch_check
from agentctl.landpatterns import REDGATE
from agentctl.ports import InboxSink


class BatchCheckStage:
    """The check of the assembled tip (an infra failure checked again, a stall held, a pass pushed after its drift check):
    its verdict as the run's result, or None for a failure to bisect."""

    def __init__(self, r: BatchRound, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.r = r

    def check_once(self) -> tuple[Any, str, Any]:
        """The batch's check, again while its failure is an infra failure's (AN INFRA FAILURE IS NO BISECT)."""
        data = self.r.it["data"]
        for attempt in range(BATCH_INFRA_RETRIES + 1):
            ok, out, stalled = batch_check(self.r.repo, self.r.d, self.r.tree, self.r.base, self.r.tip, self.r.clock, self.r.st,
                                           data.get("cls") or "check", self.r.depth, self.r.runs, range_base=self.r.range_base,
                                           machine=self.r.machine, inbox=self.inbox)
            infra = None if ok or stalled else batch_infra_failure(out)
            if not infra or attempt == BATCH_INFRA_RETRIES:
                break
            wlog(self.r.d, f"batch {self.r.bid}: {self.r.tip[:10]} failed on infra ({infra}): checked again, not bisected")
        return ok, out, stalled

    def check(self) -> Optional[int]:
        """The check of the tip: its verdict as the run's result, or None for a failure to bisect."""
        ok, out, stalled = self.check_once()
        self.r.reread()
        if stalled:
            self.r.move("held", {"why": "stalled"}, severity="escalate",
                      text=f"HELD: the batch check of {self.r.tip[:10]} ({len(self.r.members)} change(s)) stalled twice on a "
                           "fresh sbt server; checked again in 30 min")
            return 0
        if ok and self.r.depth == "red":  # pre-checked as one while red: the verdict kept, blocked by the red again
            return self.r.prechecked(self.r.members, self.r.tip, "its red pre-check passed")
        if ok:
            return self.passed()
        if REDGATE.search(out or ""):
            batch_move(self.r.st, self.r.it, "assembling", text=f"batch {self.r.bid}: the gate went red", cause="gate-red")
            return 0
        self.r.move("bisecting", {"failed_out": (out or "")[-20000:]},
                  text=f"batch {self.r.bid}: {self.r.tip[:10]} failed its check; bisecting")
        return None

    def passed(self) -> int:
        drift, dout = batch_drift_check(self.r.repo, self.r.d, self.r.tree, self.r.base, self.r.tip,
                                        self.r.it["data"].get("cls") == "red")
        self.r.reread()
        if drift is False:
            return batch_drift_split(self.r.repo, self.r.d, self.r.st, self.r.it, self.r.members, self.r.tree, dout)
        batch_move(self.r.st, self.r.it, "pushing", {"runs": self.r.runs},
                   text=f"batch {self.r.bid}: {self.r.tip[:10]} passed its check" + (" and its drift check" if drift else ""))
        return 0
