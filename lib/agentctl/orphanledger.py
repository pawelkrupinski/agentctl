# agentctl, part `orphanledger`: one orphan pass's books: the orphans' records, the fixers sent, the submits spent
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from dataclasses import dataclass, field
from typing import Any, Optional
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_at
from agentctl.paths import recovery_dir
from agentctl.orphanfixer import orphan_fixers_path


ORPHAN_PER_PASS = 3


@dataclass
class Orphan:
    """One orphan of a pass: its worktree, commits, change key, last land verdict, its record in orphans.json (rec)
    and its change items (worktree_change_items)."""
    wt: str
    commits: Any
    key: str
    verdict: Optional[str]
    rec: dict[str, Any]
    items: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return os.path.basename(self.wt)


class OrphanLedger:
    """One pass's books: did (what it says), st is orphans.json (each orphan's record by its change key: a state dict,
    never the store), fixers the orphan fixers sent (by worktree); `acted` counts the submits, ORPHAN_PER_PASS a pass."""

    def __init__(self, did: list[str], now: float) -> None:
        self.did, self.now = did, now
        self.acted = 0
        self.path = recovery_dir("orphans.json")
        self.st = read_record(self.path) or {}  # after park_duty: a released park's records are gone (its one submit again)
        self.fixers = read_record(orphan_fixers_path()) or {}
        self.fixers_changed = self.fixer_sent = False

    def record(self, key: str, wt: str) -> dict[str, Any]:
        return self.st.get(key) or {"worktree": wt, "first": iso_at(self.now), "actions": []}

    def spend(self) -> bool:
        """One more submit this pass; False when the pass's submits are spent (a few a pass: the queue is shared)."""
        if self.acted >= ORPHAN_PER_PASS:
            return False
        self.acted += 1
        return True

    def save(self) -> None:
        write_json(self.path, self.st)
        if self.fixers_changed:
            write_json(orphan_fixers_path(), self.fixers)
