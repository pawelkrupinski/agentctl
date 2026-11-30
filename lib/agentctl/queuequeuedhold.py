# agentctl, part `queuequeuedhold`: a queued change's holds before it may start: its deadline, a conflict with main, a stack parent or an older change
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import remote
from agentctl.conflicts import conflict_cause, conflict_paths
from agentctl.queueslots import queue_verdict
from agentctl.changelap import lap_change_deadline
from agentctl.overlapcheck import main_conflict
from agentctl.queueinfra import requeue_infra
from agentctl.queuechangewaits import queued_waiting_on_changes
from agentctl.ports import InboxSink, RunsReader, TimeSource


class QueuedHold:
    """ChangePass.queued_hold's stage: what holds, or rejects, a queued change."""

    def __init__(self, repo: Any, d: Any, st: Any, t: Any, todo: Any, facts: Any, stacks: Any, *, behind_said: dict[Any, Any],
                 clock: TimeSource, identity_known: dict[Any, Any], overlap_known: dict[Any, Any],
                 production: dict[str, bool], runs: RunsReader, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.behind_said, self.clock, self.identity_known = behind_said, clock, identity_known
        self.overlap_known, self.production, self.runs = overlap_known, production, runs
        self.repo, self.d, self.st, self.t, self.todo, self.facts, self.stacks = repo, d, st, t, todo, facts, stacks

    def lapsed(self, e: Any, it: Any, state: Any, alive: Any, did: Any) -> Any:
        """Checking past its deadline with no live checker: back to the queue (infra)."""
        if state == "checking" and not alive and self.t > it["deadline"]:
            requeue_infra(self.st, self.d, e, "its check passed its deadline with no live checker", self.t, inbox=self.inbox)
            did.append(f"{e['id']}: re-queued (checking past its deadline)")
            return True
        return False

    def queued_hold(self, e: Any, state: Any, alive: Any, fix: Any, did: Any) -> Any:
        """A queued entry: its deadline lapsed, rejected where it no longer applies on main, held for a parent or an
        overlapping older change."""
        if state != "queued":
            return False
        lap_change_deadline(self.st, e, "queued", self.t)  # past its deadline: said, re-deadlined (A HELD WAIT IS NO ESCALATION)
        if alive:
            return False
        gone = main_conflict(self.repo, e, self.overlap_known)
        if gone:  # it no longer applies on main itself: said now, never after a wait for a tree or an older change
            self.reject_stale(e, gone)
            did.append(f"{e['id']}: rejected (no longer applies on main)")
            return True
        lines, waits = queued_waiting_on_changes(
            self.repo, self.d, self.st, self.t, e, fix, self.todo, self.facts, self.stacks, behind_said=self.behind_said,
            clock=self.clock, identity_known=self.identity_known, overlap_known=self.overlap_known,
            production=self.production, runs=self.runs, inbox=self.inbox)
        did += lines
        return bool(waits)

    def reject_stale(self, e: Any, gone: Any) -> Any:
        # policy: no-longer-applies
        queue_verdict(self.st, self.d, e, "rejected", f"NOT LANDED: the change no longer applies on {remote()}/main "
                      f"{gone[0][:10]} (main moved since QUEUED{conflict_cause(self.repo, e.get('base'), gone[0], gone[1])}"
                      f"): rebase onto {remote()}/main and land again (it keeps its place in the queue)",
                      conflict_files=conflict_paths(gone[1]), decided_on=gone[0])
