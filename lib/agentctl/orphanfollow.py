# agentctl, part `orphanfollow`: what an orphan gets once it has had its one action (or none): submitted again on infra, one fixer, then a person
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Optional
from agentctl.timefmt import iso_at, parse_time
from agentctl.fixerknobs import knob_orphan_fixers, knob_orphan_idle
from agentctl.orphanlands import orphan_land_entry
from agentctl.orphaninfra import ORPHAN_INFRA_BACKOFF, ORPHAN_REAL_FAILURE, orphan_infra, store_answers
from agentctl.orphanfixer import orphan_dispatch, orphan_fixers_alive
from agentctl.orphanalert import orphan_escalate
from agentctl.orphansubmit import submit_orphan
from agentctl.orphanledger import Orphan, OrphanLedger
from agentctl.orphanalert import orphan_fixer_told
from agentctl.ports import InboxSink


class OrphanFollowUp:
    """The pass's second half: an orphan that was acted on, or that goes straight to a person (escalate)."""

    def __init__(self, store: Any, repo: str, ledger: OrphanLedger, lands: Any, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.store, self.repo, self.ledger, self.lands = store, repo, ledger, lands

    def escalate(self, o: Orphan, what: str, verdict: Optional[str]) -> None:
        """No action taken (what says why): UNLANDED ORPHAN, to a person."""
        o.rec["actions"].append({"at": iso_at(self.store.clock()), "what": what})
        self._to_person(o, verdict)

    def _to_person(self, o: Orphan, verdict: Optional[str]) -> None:
        self.ledger.did += orphan_escalate(self.store, self.repo, o.wt, o.name, o.commits, o.key, o.rec, verdict, inbox=self.inbox)

    def after_action(self, o: Orphan, now: float) -> None:
        """Its action had its verdict: infra (submitted again), else, its time up, one fixer, then a person."""
        last_at = parse_time(o.rec["actions"][-1]["at"]).timestamp()
        after = self._verdict_since(o, last_at)
        if after is not None and orphan_infra(after):  # (3) infra, not the change: submitted again, never escalated
            self._infra_retry(o, after, last_at, now)
        elif now - last_at >= knob_orphan_idle():  # its action had its time
            self._fixer_or_person(o, after if after is not None else o.verdict)

    def _verdict_since(self, o: Orphan, last_at: float) -> Optional[str]:
        """The land verdict since its last action, or None; a submit that was itself refused: that is its verdict."""
        e = orphan_land_entry(o.wt, self.lands)
        after = str(e.get("verdict") or "") if e and float(e.get("at") or 0) >= last_at - 1 else None
        msg = str(o.rec["actions"][-1].get("msg") or "")
        return msg if msg.startswith("not landed again:") else after

    def _infra_retry(self, o: Orphan, after: str, last_at: float, now: float) -> None:
        n = int(o.rec.get("infra_retries") or 0)
        if now - last_at < ORPHAN_INFRA_BACKOFF[min(n, len(ORPHAN_INFRA_BACKOFF) - 1)]:
            return
        if not store_answers(self.store):
            if o.rec.get("infra_said") != after[:120]:
                o.rec["infra_said"] = after[:120]
                self.ledger.did.append(f"orphan {o.name}: its last try failed on infra ({after[:120]}); retried when the "
                                "store answers")
            return
        if not self.ledger.spend():
            return
        o.rec["infra_retries"] = n + 1
        submit_orphan(self.store, self.repo, o, n + 2, infra=after[:200], inbox=self.inbox)
        self.ledger.did.append(f"orphan {o.name}: submit again (its last try failed on infra: {after[:120]})")

    def _fixer_or_person(self, o: Orphan, real: Optional[str]) -> None:
        """(4) A real failure gets one fixer, then a person; anything else goes to a person."""
        rw = os.path.realpath(o.wt)
        if real and ORPHAN_REAL_FAILURE.search(real) and rw not in self.ledger.fixers:
            self._fixer(o, rw, real)
            return
        if rw in self.ledger.fixers and o.rec["actions"][-1]["what"] != "fixer":
            o.rec["actions"].append({"at": iso_at(self.store.clock()), "what": "fixer (ended unlanded)", "msg": self.ledger.fixers[rw].get("msg")})
        self._to_person(o, real)

    def _fixer(self, o: Orphan, rw: str, real: str) -> None:
        now = self.store.clock()
        if self.ledger.fixer_sent or len(orphan_fixers_alive()) >= knob_orphan_fixers():
            self.ledger.did.append(f"orphan {o.name}: a fixer waits for a free slot ({real[:80]})")
            return
        _ok, line = orphan_dispatch(self.repo, o.wt, o.name, real, now)
        orphan_fixer_told(o.wt, o.name, real, inbox=self.inbox)
        o.rec["actions"].append({"at": iso_at(now), "what": "fixer", "msg": line})
        self.ledger.fixers[rw] = {"at": iso_at(now), "key": o.key, "msg": line, "verdict": real[:300]}
        self.ledger.fixers_changed = self.ledger.fixer_sent = True
        self.ledger.did.append(f"orphan {o.name}: fixer dispatched ({real[:120]}): {line}")
