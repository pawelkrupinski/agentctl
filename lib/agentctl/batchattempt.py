# agentctl, part `batchattempt`: one run of the batch executor on its tree: the check of the assembled tip, then the bisect of a failed one
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.batchitem import batch_move
from agentctl.batchround import BatchRound
from agentctl.batchcheckstage import BatchCheckStage
from agentctl.batchbisect import BatchBisect
from agentctl.ports import InboxSink


class BatchCheck:
    """One run of the batch executor on its tree: the check of the assembled tip (BatchCheckStage) and, for a failed check,
    the bisect and what its culprit's judgement does (BatchBisect)."""

    def __init__(self, r: BatchRound, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.r = r

    def run(self) -> int:
        r = self.r
        if not r.members:
            batch_move(r.st, r.it, "assembling", text=f"batch {r.bid}: its changes are gone")
            return 0
        if r.it["state"] == "checking":
            done = BatchCheckStage(r, inbox=self.inbox).check()
            if done is not None:
                return done
        return BatchBisect(r, inbox=self.inbox).bisect_failed()
