# agentctl, part `redpending`: a pending fix: following its work to main and judging it (FixPending).
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redpendingcase import PendingCase
from agentctl.redpendingfollow import FixFollow
from agentctl.redpendingowner import OwnerFix
from agentctl.redpendingended import EndedFix
from agentctl.redpendingproof import FixProof
from agentctl.redpendingdeadline import VerifyDeadline


class FixPending(PendingCase):
    """A fix-pending red judged on one tick: its fix followed to main, its verification, its give-up. Each stage answers
    what the tick did (a list of lines), or None for the next stage; a stage may move the red on (refresh)."""

    def run(self) -> Any:
        follow, owner, ended = FixFollow(self), OwnerFix(self), EndedFix(self)
        for stage in (follow.waits_on, follow.waits_pin, follow.cleared_while_waiting, follow.set_aside, follow.landed_on_main, follow.other_reds_fix, follow.adopt_fix,
                      owner.owner_fix, owner.verify_fix, ended.ended_fix):
            done = stage()
            if done is not None:
                return done
        return self.verification()

    def verification(self) -> Any:
        proof, deadline = FixProof(self), VerifyDeadline(self)
        proof.read_run()
        for stage in (proof.run_cleared, proof.run_refuted, proof.run_before_fix, deadline.slot_wait, deadline.dispatch_outside,
                      deadline.give_up, deadline.verify_by_deadline, deadline.dispatch_missed, deadline.deadline):
            done = stage()
            if done is not None:
                return done
        return []
