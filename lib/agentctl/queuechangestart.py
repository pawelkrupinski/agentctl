# agentctl, part `queuechangestart`: a queued or checking change's way to its executor: a lapsed check, a retry to wait for, a batch's tree, or the start
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.policy import policy_blocks
from agentctl.queuehold import note_hold
from agentctl.queueslots import check_tree_slot
from agentctl.changelap import regen_hold_overdue
from agentctl.entrychecks import spawn_executor
from agentctl.queuebatchfirst import batch_goes_first, behind_batch, check_tree_slot_free
from agentctl.queuechangewaits import retry_hold
from agentctl.queuepushstep import said_once
from agentctl.ports import LeaseSet


class ChangeStart:
    """The stages of ChangePass.check that end in an executor started (or the hold that keeps it from starting)."""

    def __init__(self, repo: Any, d: Any, st: Any, t: Any, held: Any, pheld: Any, batch_seq: Any, behind_said: Any,
                 policy_said: Any, leases: LeaseSet) -> None:
        self.behind_said, self.policy_said, self.leases = behind_said, policy_said, leases
        self.repo, self.d, self.st, self.t, self.held, self.pheld, self.batch_seq = repo, d, st, t, held, pheld, batch_seq

    def retrying(self, e: Any, alive: Any) -> Any:
        """A regeneration hold overdue, a live checker, or a retry still to come: nothing to start."""
        if e.get("regen_hold") and regen_hold_overdue(self.st, self.d, e, self.t):
            return True
        if alive or e.get("retry_after", 0) > self.t:
            if not alive:  # said on its item: `land status` shows every wait (changekind.py, no held change silent)
                note_hold(self.st, e, *retry_hold(e), self.t)
            return True
        return False

    def batch_hold(self, e: Any, fix: Any, did: Any) -> Any:
        """The next free check tree is a batch's: the assembling or pushing batch, or the push or backlog batch to come."""
        st, t = self.st, self.t
        first = None if fix else batch_goes_first(st, self.d, ("assembling", "pushing"))
        if first:  # the next free check tree is the batch's: to assemble it, or to push from its own tree
            did += behind_batch(e, first, "check", self.behind_said)
            note_hold(st, e, "batch", f"its check waits for batch {first['id']} ({first['state']})", t, batch=first["id"])
            return True
        for ids, key, kind, line in ((self.pheld, "push batch", "push-batch", "its round waits for the next push batch"),
                                     (self.held, "backlog", "backlog-batch", "its check waits for the next backlog batch")):
            if not fix and e["id"] in ids:  # THE PUSH BATCH / THE BACKLOG BATCH checks it with others
                said_once(e, key, f"{e['id']}: {line}", did, self.behind_said)
                note_hold(st, e, kind, line, t)
                return True
        return False

    def start(self, e: Any, fix: Any, did: Any) -> Any:
        """Its executor started, if a check tree is free (and not the last one, kept for an older batch)."""
        st = self.st
        slot = check_tree_slot(st, self.repo, self.d, fix=fix, leases=self.leases)
        if not slot:
            note_hold(st, e, "trees", "every check tree is busy (a check slot)", self.t)
            return
        if not fix and self.batch_seq is not None and self.batch_seq < e["seq"] \
                and not check_tree_slot_free(st, self.repo, self.d, leases=self.leases) \
                and policy_blocks("older-batch", st, e["id"], "the last free check tree kept for the older batch",
                                  said=self.policy_said):
            slot[1].release()  # AGE ORDER: the last free tree is the older changes' batch's
            said_once(e, "older batch", f"{e['id']}: its check waits: the last free tree goes to the older changes' batch", did,
                      self.behind_said)
            note_hold(st, e, "older-batch", "the last free check tree goes to the older changes' batch", self.t)
            return
        slot[1].release()  # the executor takes it again itself
        note_hold(st, e, "starting", "its executor is starting its check", self.t)
        spawn_executor(self.repo, self.d, e["id"])
        did.append(f"{e['id']}: executor started")
