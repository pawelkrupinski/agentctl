# agentctl, part `orphanpass`: one maintain pass over the orphans: one action each (a submit from a throwaway tree, again on infra; one fixer for a real failure), then UNLANDED ORPHAN
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.superseded import superseded_duty
from agentctl.changeitems import worktree_change_items
from agentctl.park import park_duty
from agentctl.orphanledger import Orphan, OrphanLedger
from agentctl.orphanlands import land_entries_once
from agentctl.orphans import orphan_candidates
from agentctl.orphanfollow import OrphanFollowUp
from agentctl.orphanact import OrphanAct
from agentctl.blameworktree import blame_drop_revert_worktree
from agentctl.ports import InboxSink


def orphan_duty(store: Any, repo: str, dry_run: bool, now_: float, *, inbox: InboxSink) -> list[str]:
    """One maintain pass over the orphans of the clone `repo`: one action each, then UNLANDED ORPHAN. Returns what it
    did."""
    if not os.path.isdir(repo):
        return []
    return OrphanPass(store, repo, dry_run, now_, inbox=inbox).run()


class OrphanPass:
    """One maintain pass: the ledger keeps its books (the records, the fixers sent, the submits spent), the follow-up what
    an orphan gets after its action."""

    def __init__(self, store: Any, repo: str, dry_run: bool, now_: float, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.store, self.repo, self.dry_run, self.now = store, repo, dry_run, now_
        self.ledger = OrphanLedger(superseded_duty(repo, store, dry_run, inbox=inbox) + park_duty(repo, store, dry_run, now_, inbox=inbox), now_)
        self.lands = land_entries_once()  # one inbox read for the whole pass
        follow_up = OrphanFollowUp(store, repo, self.ledger, self.lands, inbox=inbox)
        self.action = OrphanAct(store, repo, self.ledger, self.lands, follow_up, inbox=inbox)

    def run(self) -> list[str]:
        dead: list[Any] = []
        refused: list[Any] = []
        cands = orphan_candidates(self.repo, self.store, None, dead,  # None: worktree activity is read off file mtimes, on the wall
                                   refused, self.lands)
        for wt, key, why in refused:  # not for landing: said once, never submitted, never escalated
            rec = self.ledger.record(key, wt)
            if rec.get("refused") != why:
                self.ledger.did.append(f"orphan {os.path.basename(wt)}: not submitted ({why})")
                rec["refused"] = why
            self.ledger.st[key] = rec
        for wt, why in dead:  # a dead blame revert: never submitted; blame's own worktree removed (only its reverts in it)
            name = os.path.basename(wt)
            self.ledger.did.append(f"orphan {name}: not submitted ({why})" if self.dry_run else
                            f"orphan {name}: not submitted ({why}); "
                            f"{blame_drop_revert_worktree(self.repo, wt, None, why, self.store, self.ledger.now)}")
        for wt, commits, key, verdict in cands:
            self._orphan(Orphan(wt, commits, key, verdict, self.ledger.record(key, wt)))
        if not self.dry_run:
            self.ledger.save()
        return self.ledger.did

    def _orphan(self, o: Orphan) -> None:
        if self.dry_run:
            self.ledger.did.append(f"orphan {o.name}: {len(o.commits)} commit(s); last verdict: {o.verdict or 'never landed'}")
            return
        o.items = worktree_change_items(o.wt, self.store)
        if self.action.act(o, self.now):
            self.ledger.st[o.key] = o.rec
