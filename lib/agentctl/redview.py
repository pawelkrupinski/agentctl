# agentctl, part `redview`: how a red reads (ci-why, the status line, `red status`): its state, holder or offer, deadline
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redrecord import RED_RECURRING
from agentctl.redfixes import red_refuted
from agentctl.ask import red_decided_view
from agentctl.culpritnote import blame_status
from agentctl.redfixview import FixPendingView
from agentctl.redleasedview import LeasedView
from agentctl.redblockedview import BlockedView
from agentctl.timefmt import local_hhmm
from agentctl.ports import Item, RedStore


def red_view(store: RedStore, it: Item, t: float | None = None) -> tuple[Any, Any]:
    """(text, short) of one red, its blame (a revert, its lander revived: blame.py) said with it."""
    text, short = red_decided_view(it["data"], *red_view_state(store, it, t))
    bl = blame_status(it["data"])
    return (f"{text} -- {bl[0]}", f"{short}; {bl[1]}") if bl else (text, short)


class RedViewer:
    """How one red reads (its state, holder or offer, deadline): (text, short), a method per state of the red."""

    def __init__(self, store: Any, it: dict[str, Any], t: float) -> None:
        self.store, self.it, self.t = store, it, t
        self.d = it["data"]
        self.at = local_hhmm(it["deadline"])
        refuted = len(red_refuted(self.d))
        self.rec = f" -- recurring: {refuted} fixes refuted" if refuted >= RED_RECURRING else ""

    def read(self) -> tuple[Any, Any]:
        st = self.it["state"]
        if st == "red":
            return "observed: offered at the next tick", "offering"
        if st == "fix-pending":
            return FixPendingView(self.d, self.it, self.t, self.rec, local_hhmm).read()
        if st == "leased":
            return LeasedView(self.store, self.d, self.t, self.rec, local_hhmm).read()
        if st == "blocked-external":
            return BlockedView(self.store, self.it, self.d).read()
        return self.offered() if st == "offered" else (st, st)

    def offered(self) -> tuple[str, str]:
        d, it = self.d, self.it
        off = self.store.offer_of(f"red:{it['id']}") or {}
        tier = d.get("tier") or "fresh"
        reason = off.get("reason") or "awaiting a taker"
        late = " (ESCALATED)" if it.get("level") else ""
        return (f"offered{late}: {tier} tier, {reason}; escalates {self.at} (`agentctl red claim {d['key']} --worktree .`){self.rec}",
                f"offered{late}: {tier}, {reason}")


def red_view_state(store: Any, it: dict[str, Any], t: float | None = None) -> tuple[Any, Any]:
    """(text, short) of one red's state."""
    return RedViewer(store, it, t if t is not None else store.clock()).read()


def red_lines(st: dict[str, Any] | None, indent: str = "  ") -> list[str]:
    return [f"{indent}fixing: {st['text']}"] if st else []


