# agentctl, part `redleasedview`: how a leased red reads: its holder, its worktree and family, when its lease lapses
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from collections.abc import Callable
from typing import Any
from agentctl.statefile import read_record
from agentctl.redknobs import knob_red_held_idle
from agentctl.paths import tilde
from agentctl.redrecord import red_lease
from agentctl.leases import LeaseKinds, lease_meta
from agentctl.owners import owner_record_path
from agentctl.redheldidle import red_owned_progress_at


def red_lease_lapses(row: dict[str, Any], d: dict[str, Any], t: float) -> float:
    """When red d's live lease row lapses with no progress: its expiry -- or, held by an owner (renewed by its beat), its
    RED_HELD_IDLE past the red's own progress (redheldidle.py)."""
    if LeaseKinds.is_owned(row):
        return max(float(row.get("acquired_at") or t), red_owned_progress_at(row, d)) + float(knob_red_held_idle())
    return float(row.get("expires_at") or t)


def _owner_family_of(m: dict[str, Any]) -> str | None:
    """The family of an owned lease that names no worktree of its own, else None."""
    return m.get("family") if not m.get("worktree") and m.get("kind") == "owned" else None


class LeasedView:
    """How one leased red reads (`d`: its data, `t`: now, `rec`: the recurring note, `hhmm`: a time of day): (text, short)."""

    def __init__(self, store: Any, d: dict[str, Any], t: float, rec: str, hhmm: Callable[[float], str]) -> None:
        self.store, self.d, self.t, self.rec, self.hhmm = store, d, t, rec, hhmm

    def read(self) -> tuple[str, str]:
        row = self.store.get(red_lease(self.d["key"])) or {}
        m = lease_meta(row)
        who = m.get("who") or str(row.get("holder") or "?").split(":")[-1]
        exp = self.hhmm(red_lease_lapses(row, self.d, self.t))
        wt = self.lease_worktree(m)
        sess = f", session {str(m['session'])[:8]}" if m.get("session") else ""
        return (f"{who} ({wt}{sess}, leased{self.lease_family(m)}; lapses {exp} without progress)"
                + (f" -- {m['note']}" if m.get("note") else "") + self.rec,
                f"{who.replace('movies-wt-', '').replace('red-fixer-', 'fixer ')} leased ({os.path.basename(wt)})")

    def lease_worktree(self, m: dict[str, Any]) -> str:
        family = _owner_family_of(m)  # an owner's red names no worktree: the owner's ONE worktree
        owner = read_record(owner_record_path(family)) if family else None
        return tilde(str(m.get("worktree") or (owner or {}).get("worktree") or "?"))

    def lease_family(self, m: dict[str, Any]) -> str:
        prim = str(m.get("primary") or "").split("/")[-1]  # a sibling's primary red; an owner's red has none
        return f" [family {m['family']}{', with ' + prim if prim else ''}]" if m.get("family") else ""
