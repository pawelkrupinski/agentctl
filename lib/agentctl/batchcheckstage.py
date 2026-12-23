# agentctl, part `batchcheckstage`: the check of a batch's tip: an infra failure checked again, a stall held, a pass pushed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.waitingdir import wlog
from agentctl.batchitem import batch_move
from agentctl.batchinfra import BATCH_INFRA_RETRIES, batch_infra_failure
from agentctl.batchround import BatchRound
from agentctl.batchrun import batch_check
from agentctl.landpatterns import REDGATE
from agentctl.ports import InboxSink
from agentctl.batchrecord import attempt_checked, attempt_ended


def check_verdict(ok: Any, out: str, stalled: Any) -> str:
    """The recorded verdict of a batch check: green, stalled, gate-red (main went red meanwhile) or failed."""
    if stalled or ok:
        return "stalled" if stalled else "green"
    return "gate-red" if REDGATE.search(out or "") else "failed"


class BatchCheckStage:
    """The check of the assembled tip (an infra failure checked again, a stall held, a pass pushed):
    its verdict as the run's result, or None for a failure to bisect."""

    def __init__(self, r: BatchRound, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.r = r

    def check_once(self) -> tuple[Any, str, Any]:
        """The batch's check, again while its failure is an infra failure's (AN INFRA FAILURE IS NO BISECT)."""
        data = self.r.it["data"]
        attempt = 0
        while True:
            ok, out, stalled = batch_check(self.r.repo, self.r.d, self.r.tree, self.r.base, self.r.tip, self.r.clock, self.r.st,
                                           data.get("cls") or "check", self.r.depth, self.r.runs, range_base=self.r.range_base,
                                           machine=self.r.machine, inbox=self.inbox, leases=self.r.leases)
            infra = None if ok or stalled else batch_infra_failure(out)
            if not infra or attempt == BATCH_INFRA_RETRIES:
                return ok, out, stalled
            wlog(self.r.d, f"batch {self.r.bid}: {self.r.tip[:10]} failed on infra ({infra}): checked again, not bisected", self.r.clock.time())
            attempt += 1

    def check(self) -> Optional[int]:
        """The check of the tip: its verdict as the run's result, or None for a failure to bisect."""
        start = self.r.clock.time()
        ok, out, stalled = self.check_once()
        verdict = check_verdict(ok, out, stalled)
        gate_red = verdict == "gate-red"
        self.r.record(lambda a: attempt_checked(a, verdict, start, self.r.clock.time()))
        self.r.reread()
        if stalled:
            self.r.record(lambda a: attempt_ended(a, "held", self.r.clock.time(), why="stalled"))
            self.r.move("held", {"why": "stalled"}, severity="escalate",
                      text=f"HELD: the batch check of {self.r.tip[:10]} ({len(self.r.members)} change(s)) stalled twice on a "
                           "fresh sbt server; checked again in 30 min")
            return 0
        if ok and self.r.depth == "red":  # pre-checked as one while red: the verdict kept, blocked by the red again
            return self.r.prechecked(self.r.members, self.r.tip, "its red pre-check passed")
        if ok:
            return self.passed()
        if gate_red:
            self.r.record(lambda a: attempt_ended(a, "gate-red", self.r.clock.time()))
            batch_move(self.r.st, self.r.it, "assembling", text=f"batch {self.r.bid}: the gate went red", cause="gate-red")
            return 0
        self.r.move("bisecting", {"failed_out": (out or "")[-20000:]},
                  text=f"batch {self.r.bid}: {self.r.tip[:10]} failed its check; bisecting")
        return None

    def passed(self) -> int:
        """A pass is pushed: the batch lands on its checks, and Main's own drift rows judge it after (the owner, 2026-12-03)."""
        batch_move(self.r.st, self.r.it, "pushing", {"runs": self.r.runs}, text=f"batch {self.r.bid}: {self.r.tip[:10]} passed its check")
        return 0
