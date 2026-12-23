# agentctl, part `redpendingowner`: a fix filed with the owner, or an owner block's check passed: a green run proves it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.redpendingcase import PendingCase
from agentctl.timefmt import iso_at
from agentctl.agewords import fmt_age
from agentctl.workflowdispatch import red_verify_dispatch
from agentctl.red import red_move
from agentctl.redverifyslot import red_fix_since


class OwnerFix:
    """A fix filed with the owner, or an owner block's check passed. Each stage answers what the tick did (a list of lines),
    or None for the next stage."""

    def __init__(self, case: PendingCase) -> None:
        self.case = case

    def owner_fix(self) -> list[str] | None:
        """An owner-only repo's fix, filed with the owner (red owner-push): a green run proves it."""
        case = self.case
        f, it, t = case.f, case.it, case.t
        if f.get("status") != "owner":
            return None
        if case.cleared():
            return case.fix_ok(f"FIX OK: {case.what} cleared after its fix went to the owner ({f.get('entry')})")
        if t - red_fix_since(it) >= case.give_up_after():
            return case.unverifiable(f"its owner push ({f.get('entry')}: `{f.get('cmd')}`) is unproven "
                                     f"{fmt_age(t - red_fix_since(it))} after it was filed")
        if t >= it["deadline"]:  # the owner has not pushed yet, or no gate run has decided since: said again
            line = f"RED OWNER PUSH WAITING: {case.what}: `! {f.get('cmd')}` ({fmt_age(t - red_fix_since(it))} since filed)"
            case.inbox.write("red", line, [line], [], 1)
            red_move(case.store, it, "fix-pending", line, severity="escalate")
            return [line]
        return []

    def verify_fix(self) -> list[str] | None:
        """An owner block's check passed: the next decided run says whether it is fixed."""
        case = self.case
        d, f, it = case.d, case.f, case.it
        if f.get("status") != "verify":
            return None
        after = case.run_after_fix(case.latest_run())
        if case.cleared():
            return case.fix_ok(f"FIX OK: {case.what} cleared after its owner block's check passed", close=False,
                               stop=("its verifying run is green", "red verified"))
        if case.obs is not None and after and d["key"] in case.obs:
            return self.verify_refuted()
        if not d.get("gate") and not f.get("verify_dispatched"):
            line = red_verify_dispatch(case.o_r, case.repo, d.get("workflow"), "", (d.get("last_run") or {}).get("databaseId"), case.t)
            case.store.update_item("red", it["id"], it["version"], {"fix": {**f, "verify_dispatched": iso_at(case.t), "verify": line}})
            if line.startswith("dispatched"):
                return [line]
            case.reload()
        return self.verify_unfinished()

    def verify_refuted(self) -> list[str]:
        """The run after its block cleared still fails: offered again."""
        case = self.case
        f, d = case.f, case.d
        if f.get("claimed"):  # its fixer said "already fixed" and the run refutes it: that fixer's attempt failed
            return case.offered_again(f"{case.what}: still red after its fixer found it already fixed: offered again",
                                      f"re-offered {case.what} (not fixed after all)", attempts=int(d.get("attempts") or 0) + 1)
        if f.get("awaiting"):  # the run it awaited still fails this way: nobody's fix was refuted
            return case.offered_again(f"{case.what}: still red on #{f['awaiting']}, the run it awaited: offered again",
                                      f"re-offered {case.what} (still red on #{f['awaiting']})")
        return case.offered_again(f"{case.what}: still red after its block cleared: offered again",
                                  f"re-offered {case.what} (still red after its block)")

    def verify_unfinished(self) -> list[str]:
        """NO VERIFY CAN COME: its verifying dispatch failed, or no decided run came by the deadline -- a fix-pending with
        no fix on its way never rests (Archive recording #823, 2026-10-29: the dispatch was refused with HTTP 400, its
        workflow runs only on demand, and the red sat "fix None verify" for 19 h, escalating every 3 h, no fixer)."""
        case = self.case
        d, f, it, t = case.d, case.f, case.it, case.t
        failed = str(f.get("verify") or "").startswith("FIX UNVERIFIED:")  # refused; "until its next scheduled run" waits
        if failed or t - it["entered_at"] >= case.give_up_after():
            return case.unverifiable(f"its verifying run could not start ({str(f.get('verify'))[:120]})"
                                     if failed else f"no decided {d.get('workflow')} run "
                                                    f"{fmt_age(t - it['entered_at'])} after it entered verify")
        if t >= it["deadline"]:
            red_move(case.store, it, "fix-pending", f"RED {case.what}: unverified {fmt_age(t - it['entered_at'])} after its block",
                     severity="escalate")
            return [f"escalated {case.what}: unverified"]
        return []
