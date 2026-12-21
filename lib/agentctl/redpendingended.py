# agentctl, part `redpendingended`: a fix whose change ended before it landed: followed to the change that carries its work, its link lost, rejected, cancelled or superseded
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redknobs import knob_red_fix_requeue_grace
from agentctl.fixchange import red_change, red_fix_fresh
from agentctl.redfixread import FIX_OPEN
from agentctl.redrecord import lease_is_live, red_lease
from agentctl.redask import red_decision
from agentctl.red import red_move
from agentctl.redoffer import red_offer
from agentctl.redpendingcase import PendingCase
from agentctl.redfixfollow import red_entry_status, red_fix_follow, red_fix_requeue_wait
from agentctl.reddecisionfailed import red_decision_failed


def ended_text(entry: Any, status: Any) -> str:
    """What a fix change's end says: only what is known (a fix that is no change has no entry, and none has no status)."""
    return " ".join(w for w in (f"its fix change {entry}" if entry else "its fix", "ended", str(status) if status else "") if w)


class EndedFix:
    """A fix whose change ended before it landed. Each stage answers what the tick did (a list of lines),
    or None for the next stage."""

    def __init__(self, case: PendingCase) -> None:
        self.case = case

    def ended_fix(self) -> list[str] | None:
        """A fix not landed: its change ended (followed to the change that carries its work), its link no longer holds,
        or it was rejected, cancelled or superseded."""
        case = self.case
        f = case.f
        if f.get("status") == "landed":
            return None
        status, done = self.status_by_store()
        if done is not None:
            return done
        moved, ended = red_fix_follow(case.store, f, case.repo, case.t)
        if moved:
            return self.followed(moved, ended)
        if ended and red_fix_requeue_wait(case.store, f, case.t, knob_red_fix_requeue_grace()):
            return []
        return self.change_state(ended or status)

    def change_state(self, status: Any) -> list[str]:
        """What a fix whose change is in `status` (not landed) comes to: waiting, its link lost, or ended."""
        case = self.case
        f = case.f
        if status in FIX_OPEN:
            return self.link_lost() if f.get("linked") and not (case.fix and case.fix.get("entry") == f.get("entry")) else []
        return [] if case.fix else self.change_ended(status)

    def status_by_store(self) -> tuple[Any, list[str] | None]:
        """(its change's status, None) -- the store's word on it outranks the entry the facts read; (_, lines) when the
        store says it landed."""
        case = self.case
        f = case.f
        status = red_entry_status(case.facts, f.get("entry"))
        cur = red_fix_fresh(case.store, f)
        if cur is f or not cur:
            return status, None
        if cur.get("status") == "landed":
            line = f"{case.what}: fix {f.get('entry')} landed ({str(cur['sha'])[:10]}): verifying"
            red_move(case.store, case.it, "fix-pending", line, data={"fix": {**cur, "verify_since": case.t}})
            return status, [line]
        return cur.get("status"), None

    def followed(self, moved: dict[str, Any], ended: Any) -> list[str]:
        """Its change ended; the change that carries its work since landed (verifying that), or is still open (followed)."""
        case = self.case
        if moved["status"] == "landed":
            line = (f"{case.what}: its fix {case.f.get('entry')} ended {ended}; its work landed in {moved['entry']} "
                    f"({str(moved['sha'])[:10]}): verifying")
            red_move(case.store, case.it, "fix-pending", line, data={"fix": {**moved, "verify_since": case.t}})
            return [line]
        if moved["entry"] != case.f.get("entry"):
            case.store.update_item("red", case.it["id"], case.it["version"], {"fix": moved})
        return []

    def link_lost(self) -> list[str]:
        """A LINK THAT NO LONGER HOLDS IS NO FIX (2026-11-20, Order independence #89: parked on metrics-packages, linked
        through a script by a rule since dropped, while its owner held the lease): back to its holder."""
        case = self.case
        d, t = case.d, case.t
        why = f"{case.f.get('entry')} no longer links it (no Fixes-Red, nor a change to its failing step)"
        row = case.store.get(red_lease(d["key"]))
        if lease_is_live(row, t):
            red_move(case.store, case.it, "leased", f"{case.what}: {why}: its holder {row['holder']} keeps it",
                     data={"fix": None, "holder": row["holder"]})
            return [f"leased {case.what} ({why})"]
        return case.offered_again(f"{case.what}: {why}: offered again", f"re-offered {case.what} ({why})")

    def change_ended(self, status: Any) -> list[str]:
        """Its change was rejected, cancelled or superseded, and no other fix is on its way. WHY IT ENDED, where the owner
        and the next fixer read (2026-11-22, #349: "ended rejected" in red status and the inbox, the reason only in the
        change item's own `why`)."""
        case = self.case
        f, d = case.f, case.d
        why = " ".join(str((red_change(case.store, f.get("entry")) or {}).get("data", {}).get("why") or "").split())[:300]
        h = case.entry(f.get("entry"), ended_text(f.get("entry"), status) + (f": {why}" if why else ""))
        if red_decision(d):  # the owner's decided action: its change did not land -- the owner is told
            return red_decision_failed(case.store, case.it, {"attempts": case.attempts(), "fix": None,
                                                             "history": case.history_with(h)},
                                       f"NOT LANDED: {h['outcome']}", case.t)
        red_offer(case.store, case.it, f"{case.what}: {h['outcome']}: offered again",
                  data={"attempts": case.attempts(), "history": case.history_with(h), "fix": None})
        return [f"re-offered {case.what} ({h['outcome']})"]
