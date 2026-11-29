# agentctl, part `redblockedview`: how a red blocked on the owner reads: the question it waits on, or its harness fault
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.leases import red_block_of
from agentctl.redask import red_ask, red_decision
from agentctl.ask import clean_cut


class BlockedView:
    """How one blocked-external red reads (`it`: its item, `d`: its data): (text, short)."""

    def __init__(self, store: Any, it: dict[str, Any], d: dict[str, Any]) -> None:
        self.store, self.it, self.d = store, it, d

    def read(self) -> tuple[Any, Any]:
        b = red_block_of(self.it, self.store) or {}
        ask = red_ask(self.it, b)
        if ask:  # WAITING ON YOU (ask.py): the question itself, never a bare cause
            return self.waiting_on_you(b, ask)
        if red_decision(self.d):  # answered: its block is lifted, offered again at the next tick
            return "the owner's answer is in: offered again at the next tick", "re-dispatching"
        if not b:  # its block lapsed (the tick offers it again): never a stale BLOCKED ON OWNER on the status line
            return "no block holds it now: offered again at the next tick", "re-offering"
        if (b.get("meta") or {}).get("harness"):  # agentctl's own fault (redharness.py red_harness_issue): its maintainer's
            return b.get("text"), f"HARNESS FAULT: agentctl issue {(b.get('meta') or {}).get('issue')}"
        cause = self.d.get("cause")
        return b.get("text") or "BLOCKED ON OWNER", (f"BLOCKED: {cause} down" if cause else "BLOCKED ON OWNER")

    def waiting_on_you(self, b: dict[str, Any], ask: dict[str, Any]) -> tuple[str, str]:
        more = "" if str(b.get("text") or "").startswith("WAITING ON YOU") else f" -- {b.get('text')}"
        until = f"; auto-clears when {ask['until']}" if ask.get("until") else ""
        return (f"WAITING ON YOU: {ask['q']} -- {ask['how']}{until}{more}",
                f"WAITING ON YOU: {clean_cut(ask['q'], 160)} -- {ask['how']}")
