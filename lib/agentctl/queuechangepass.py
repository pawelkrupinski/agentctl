# agentctl, part `queuechangepass`: one pass of the change tick over the queued entries, a method per stage of one entry's walk
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.statemachines import change_state_of
from agentctl.waitingdir import change_item_fields
from agentctl.queueslots import checker_alive, set_change
from agentctl.changekind import classify_change, record_change_kind
from agentctl.ports import InboxSink, LeaseSet, RunsReader
from agentctl.queuechangestart import ChangeStart
from agentctl.queuequeuedhold import QueuedHold
from agentctl.queuechangewaits import queued_waiting_on_changes
from agentctl.queuecheckedpush import CheckedPush


class ChangePass:
    """One pass of tick_changes (`push` or `check`), a method per stage of one entry's walk. A stage that decides the
    entry's tick returns True (the entry goes no further); the lines it says go to `did`."""

    def __init__(self, repo: Any, d: Any, st: Any, clock: Any, t: Any, facts: Any, kinds: Any, phase: Any, todo: Any, held: Any, pheld: Any, batch_seq: Any, stacks: Any, *, runs: RunsReader, production: dict[str, bool],
                 tick_facts: dict[str, Any], missing_row_said: set[str], behind_said: dict[Any, Any], identity_known: dict[Any, Any],
                 overlap_known: dict[Any, Any], policy_said: dict[Any, Any], inbox: InboxSink, leases: LeaseSet) -> None:
        self.inbox = inbox
        self.identity_known, self.production, self.runs = identity_known, production, runs
        self.repo, self.d, self.st, self.clock, self.t, self.facts, self.kinds = repo, d, st, clock, t, facts, kinds
        self.statuses = ("checked", "pushing") if phase == "push" else ("queued", "checking")
        self.todo, self.held, self.pheld, self.batch_seq, self.stacks = todo, held, pheld, batch_seq, stacks
        self.pushing = CheckedPush(st, t, behind_said=behind_said, missing_row_said=missing_row_said, production=production,
                                   runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)
        self.starting = ChangeStart(repo, d, st, t, held, pheld, batch_seq, behind_said, policy_said, leases)
        waits_on_changes = partial(queued_waiting_on_changes, behind_said=behind_said, clock=clock, identity_known=identity_known,
                                   overlap_known=overlap_known, production=production, runs=runs, inbox=inbox)
        self.queued = QueuedHold(repo, d, st, t, todo, facts, stacks, overlap_known=overlap_known,
                                 waits_on_changes=waits_on_changes, inbox=inbox)

    def entries(self, mine: Any) -> list[str]:
        """The lines this pass says over the newest entries: `push` (the checked and interrupted pushes) or `check` (the
        rest: executors started, deadlines)."""
        did: list[str] = []
        for e in mine:
            did += self.entry(e)
        return did

    def entry(self, e: Any) -> Any:
        """The lines entry e's tick says."""
        if e.get("backlog_batch"):  # a backlog batch's member: the batch checks and pushes it (backlog_reconcile)
            return []
        if e["status"] not in self.statuses:
            return []  # (a push this tick made it landed, waiting or rejected: no check for it)
        st, t = self.st, self.t
        it = st.put_item("change", e["id"], change_state_of(e["status"]) or "queued", change_item_fields(e))
        state = it["state"]
        if state == "pushing":  # a tick that died mid-push: verified next, never pushed twice blindly
            set_change(st, self.d, e, "checked", cause="pushing", event={"text": f"{e['id']}: its push was interrupted: verified, then tried again"})
            state = "checked"
        kind = self.kinds.get(e["id"]) or classify_change(e, self.facts, t, clock=self.clock, identity_known=self.identity_known,
                                                    production=self.production, runs=self.runs, inbox=self.inbox)
        record_change_kind(st, e, kind)  # on its item, now that it surely has one (a no-op when unchanged)
        fix = kind["red_fix"]
        if state == "checked":
            return self.checked(e, fix)
        did = []
        self.check(e, it, state, fix, did)
        return did

    def checked(self, e: Any, fix: Any) -> Any:
        """A checked entry: its push, unless it waits for its retry."""
        return self.pushing.step(e, self.repo, self.d, self.st, self.clock, self.t, e, fix, self.todo, self.pheld, self.kinds)

    def check(self, e: Any, it: Any, state: Any, fix: Any, did: Any) -> Any:
        """A queued or checking entry: lapsed, held, or its executor started."""
        alive = checker_alive(self.st, e["id"])
        if self.queued.lapsed(e, it, state, alive, did) or self.queued.queued_hold(e, state, alive, fix, did):
            return
        if self.starting.retrying(e, alive) or self.starting.batch_hold(e, fix, did):
            return
        self.starting.start(e, fix, did)

