# agentctl, part `queuecheckedpush`: a checked entry's push, unless it waits for its retry
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.timefmt import hhmmz
from agentctl.queuehold import note_hold


class CheckedPush:
    """The change tick's step for a checked entry: its retry time first, then `push` (queuepushstep's _push_checked)."""

    def __init__(self, st: Any, t: Any, push: Callable[..., Any]) -> None:
        self.st, self.t, self.push = st, t, push

    def step(self, e: Any, *push_args: Any) -> Any:
        """The lines of entry e's tick: none, and the hold recorded, while its push waits for its retry."""
        if e.get("retry_after", 0) > self.t:
            note_hold(self.st, e, "retry", f"its push is retried at {hhmmz(e['retry_after'])}", self.t)
            return []
        return self.push(*push_args)
