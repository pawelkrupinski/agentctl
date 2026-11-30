# agentctl, part `fixeroutcome`: a dispatched fixer's verdict (the session's final answer), told to the inbox, its leases released with it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.timefmt import ts
from agentctl.claudefiles import bg_transcript, fixer_verdict
from agentctl.inbox import INBOX_TAIL
from agentctl.worktreelife import end_fixer_tree
from agentctl.fixersession import bg_failure, bg_turn
import re
from typing import Any


# AN ATTEMPT IS A FIXER THAT TRIED AND FAILED TO FIX (2026-11-04: RED ESCALATE 261 and FIXER FAILED 204 in a week; #728
# escalated 58 times on 11-02, each owner turn's "GAVE UP: ... the approved flip-unification stage 5 (a resolver rule
# change, outside red fixing)" counted as one more attempt at the deep tier). Not an attempt:
#   - a dispatched fixer's or owner's lease LOST TO INFRA (lapsed: the laptop asleep, the store out of reach, a wrapper
#     gone; or orphaned): offered again quietly -- a living wrapper takes its lapsed lease again itself
#     (fixer.HeldLease), and the crash-loop breaker still bounds launches that keep ending that way;
#   - "GAVE UP: already fixed": checked by the red's own probe (a newer decided run no longer failing this way) -- the
#     red is closed when it passes, else it waits in fix-pending (verify) for the run that decides it; a claim the run
#     refutes is an attempt then;
#   - "GAVE UP: needs the owner's decision / a design change", or a `decide[<category>]:` clause in it: the red goes onto
#     the owner ONCE, as the existing WAITING ON YOU (red_decision_block) with the fixer's words as its diagnosis -- never
#     offered again meanwhile.
GAVE_UP_FIXED = re.compile(r"\W*(?-i:GAVE UP):.*?(\balready (?:fixed|fixes|landed|on (?:origin/)?main)\b|\bfixed upstream\b|"
                           r"\bno fix needed\b|\bnothing (?:left )?to (?:fix|land)\b)", re.I | re.S)


GAVE_UP_DECIDE = re.compile(r"\W*(?-i:GAVE UP):.*?(\bneeds? (?:the |an? )?owner|\bowner'?s (?:choice|decision|call|approval)|"
                            r"\boutside red fixing\b|\bdesign (?:change|call|decision)\b|\bresolver (?:rule|design)\b|"
                            r"\bdecide(?:\[[\w-]+\])?:)",
                            re.I | re.S)


def fixer_quiet(verdict: Any) -> bool:
    """A verdict the reconciler acts on itself (red_lease_ended), never a RED FIXER failure in the owner's inbox: the red
    ended under the fixer (ENDED), it is already fixed (verified by its probe), or it needs the owner's decision (one
    WAITING ON YOU, from the reconciler)."""
    v = str(verdict or "")
    return v.startswith("ENDED: ") or bool(GAVE_UP_FIXED.match(v) or GAVE_UP_DECIDE.match(v))


class FixerOutcome:
    """The end of one fixer run: its verdict told, its leases released with it, its worktree retired or kept."""

    def __init__(self, record: Any, leases: Any, inbox: Any) -> None:
        self.record, self.leases, self.inbox = record, leases, inbox
        self.rec, self.wt, self.num = record.rec, leases.wt, leases.num

    def session_verdict(self, stopped: Any, text: Any) -> Any:
        """The wrapper's verdict if it stopped the session, else the session's own final line, else why it has none."""
        failure = bg_failure(self.rec.get("bg_id"))  # claude's own word on a failed session: the crash's actual error
        return stopped or fixer_verdict(text) or (
            "ended with no LANDED / GAVE UP line"
            + (f" (session {self.rec['bg_id']}: failed: {failure})" if failure else ""))

    def finish(self, stopped: Any) -> int:
        """The verdict (the session's final answer), told to the inbox, the leases released with it; the exit code."""
        rec = self.rec
        if not rec.get("transcript") and rec.get("session"):
            rec["transcript"] = bg_transcript(rec["session"])
        text = bg_turn(rec.get("transcript"))["final"]  # THIS turn's: a resumed session's transcript holds earlier ones
        verdict = self.session_verdict(stopped, text)
        line = f"RED FIXER {rec['workflow']} #{self.num}: {verdict[:300]}"
        tail = [l[:300] for l in text.splitlines()[-INBOX_TAIL:]]
        if not fixer_quiet(verdict):  # the red ended under it, already fixed, or the owner's decision: the reconciler's
            self.inbox("red fixer", line, [line], tail, 0 if verdict.startswith("LANDED") else 1, cwd=self.wt)
        self.leases.flush_meta()
        self.leases.release_all(verdict, tail)
        rc = 0 if verdict.startswith("LANDED") else 1
        rec.update(ended=ts(), rc=rc, verdict=verdict)
        self.record.save()
        if not rec.get("orphan"):  # an orphan's tree is its author's, never litter
            end_fixer_tree(self.wt, bool(rc), verdict[:200])  # a give-up or a stop: archived and retired
        print(line)
        return rc
