# agentctl, part `queuecheckedpush`: a checked entry's push, unless it waits for its retry
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import hhmmz
from agentctl.queuehold import note_hold
from agentctl.queuepushstep import push_checked
from agentctl.ports import InboxSink, LeaseSet, RunsReader


class CheckedPush:
    """The change tick's step for a checked entry: its retry time first, then `push_checked` (queuepushstep)."""

    def __init__(self, st: Any, t: Any, *, behind_said: dict[Any, Any], missing_row_said: set[str], production: dict[str, bool],
                 runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> None:
        self.inbox, self.leases = inbox, leases
        self.st, self.t, self.behind_said = st, t, behind_said
        self.missing_row_said, self.production, self.runs, self.tick_facts = missing_row_said, production, runs, tick_facts

    def step(self, e: Any, *push_args: Any) -> Any:
        """The lines of entry e's tick: none, and the hold recorded, while its push waits for its retry."""
        if e.get("retry_after", 0) > self.t:
            note_hold(self.st, e, "retry", f"its push is retried at {hhmmz(e['retry_after'])}", self.t)
            return []
        return push_checked(*push_args, behind_said=self.behind_said, missing_row_said=self.missing_row_said,
                             production=self.production, runs=self.runs, tick_facts=self.tick_facts, inbox=self.inbox, leases=self.leases)
