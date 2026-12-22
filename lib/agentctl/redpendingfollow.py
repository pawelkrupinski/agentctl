# agentctl, part `redpendingfollow`: a fix-pending red's fix followed to main: set aside, waiting on another red, landed (or not), another change adopted
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.fixchange import red_fix_fresh
from agentctl.redfixread import FIX_OPEN
from agentctl.redfixcheck import fix_reaches_red
from agentctl.red import red_close, red_move
from agentctl.redpendingcase import PendingCase
from agentctl.redwaits import RED_WAITS_ON, red_waits_on_step
from agentctl.librarypin import RED_WAITS_PIN
from agentctl.redwaitpin import red_waits_pin_step
from agentctl.workflowdispatch import red_verify_dispatch
from agentctl.redfixcandidates import fix_predates_red, red_fix_is_set_aside, red_fix_on_main, red_set_aside


class FixFollow:
    """A fix-pending red's fix followed to main. Each stage answers what the tick did (a list of lines),
    or None for the next stage."""

    def __init__(self, case: PendingCase) -> None:
        self.case = case

    # -- the stages of a fix that is not (yet) verified
    def waits_on(self) -> Any:
        case = self.case
        if case.f.get("status") == RED_WAITS_ON and not case.cleared():
            return red_waits_on_step(case.store, case.it, case.f, case.repo, case.t, looks=case.looks)
        return None

    def waits_pin(self) -> Any:
        """WAITING ON A LIBRARY PIN (librarypin.py): read this tick; once the pin contains the fix, the red is re-run."""
        case = self.case
        if case.f.get("status") == RED_WAITS_PIN and not case.cleared():
            return red_waits_pin_step(case.store, case.it, case.f, case.o_r, case.repo, case.t, pins=case.pins, dispatch=red_verify_dispatch)
        return None

    def cleared_while_waiting(self) -> list[str] | None:
        """A RED THAT RESOLVED ITSELF WHILE IT WAITED (2026-12-21, afc0be1f2e12: parked on its library pin, the dispatched run
        went green): closed as cleared, its lease released -- never read as a change that ended and offered again."""
        case = self.case
        if not (case.f.get("status") in (RED_WAITS_ON, RED_WAITS_PIN) and case.cleared()):
            return None
        red_close(case.store, case.it, "cleared", f"a newer decided run on main does not fail this way, while it waited ({case.f.get('status')})",
                  inbox=case.inbox)
        return [f"cleared {case.what}"]

    def set_aside(self) -> list[str] | None:
        """PENDING ON A FIX IT ALREADY REFUTED (or set aside): no run can verify it now; back to a fixer."""
        case = self.case
        d, f, fix = case.d, case.f, case.fix
        if not (f.get("sha") and red_fix_is_set_aside(f["sha"], red_set_aside(d, case.facts), case.facts)):
            return None
        if case.other_fix():  # another fix is on its way: it is the one verified now
            line = (f"{case.what}: its fix {f['sha'][:10]} was already set aside; fix "
                    f"{fix.get('entry') or str(fix.get('sha'))[:10]} {fix['status']}")
            red_move(case.store, case.it, "fix-pending", line,
                     data={"fix": {**fix, "verify_since": case.t} if fix["status"] == "landed" else fix})
            return [line]
        return case.offered_again(f"{case.what}: its fix {f['sha'][:10]} was already refuted: offered again",
                                  f"re-offered {case.what} (its fix {f['sha'][:10]} already refuted)")

    def landed_on_main(self) -> list[str] | None:
        """A LANDED FIX IS A COMMIT ON MAIN (redfixes, MainContainment.carrying): else, or if the failing run already held
        it, offered again; landed as another sha, verified as that one."""
        case = self.case
        f = case.f
        if not (f.get("status") == "landed" and f.get("sha")):
            return None
        on = red_fix_on_main(f, case.repo, looks=case.looks)
        done = self.not_on_main(on) or self.predates_spell(on)
        if done:
            return done
        if on is not None and on["sha"] != f["sha"]:
            line = f"{case.what}: its fix {f['sha'][:10]} landed as {on['sha'][:10]}: verifying that"
            case.refresh(red_move(case.store, case.it, "fix-pending", line, data={"fix": on}))
        return None

    def not_on_main(self, on: Any) -> list[str] | None:
        case = self.case
        f = case.f
        if on is not None or case.other_fix():
            return None
        h = case.entry(f.get("entry") or f["sha"][:10], f"its fix {f['sha'][:10]} is not on main (nor its content): offered again")
        return case.offered_again_with(h, f"re-offered {case.what} (its fix {f['sha'][:10]} is not on main)")

    def predates_spell(self, on: Any) -> list[str] | None:
        """Its failing run already contained it (fix_predates_red): no fix of this red."""
        case = self.case
        f = case.f
        if not (on is not None and fix_predates_red(case.repo, case.d, on["sha"], case.f.get("at")) and not case.other_fix()):
            return None
        h = case.entry(f.get("entry") or f["sha"][:10], f"its fix {on['sha'][:10]} landed before this red opened (its "
                                                        f"failing run contained it): offered again")
        return case.offered_again_with(h, f"re-offered {case.what} (its fix {on['sha'][:10]} predates it)")

    def other_reds_fix(self) -> list[str] | None:
        """PENDING ON ANOTHER RED'S FIX (PER RED, PER FAILING STEP: Order independence #74's swift red on 09e482c6a, the
        ios red's fix): no run of it can prove this red fixed -- offered again, never parked until the give-up. Not a red
        whose fixer said its fix IS that red's commit (WAITS ON, red_waits_on_step: `waited_on`): the commit on main is
        the verification it waited for, whatever the reading rules make of its failing job (review 2026-11-16)."""
        case = self.case
        f = case.f
        if not (f.get("sha") and not case.fix and not f.get("waited_on") and not fix_reaches_red(case.repo, f["sha"], case.d, runs=case.runs)):
            return None
        return case.offered_again(f"{case.what}: its fix {f['sha'][:10]} touches nothing its failing job reads: offered again",
                                  f"re-offered {case.what} (its fix {f['sha'][:10]} is another red's)")

    def adopt_fix(self) -> None:
        """Another change is the fix now (or its own change landed that very commit): its record, never the last one's."""
        case = self.case
        f = case.f
        if case.fix and not case.fix.get("entry") and f.get("entry"):  # its own change landed that very commit
            cur = f if f.get("status") == "landed" else red_fix_fresh(case.store, f)
            if cur and cur.get("status") == "landed" and cur.get("sha") == case.fix.get("sha"):
                case.fix = cur
        fix = case.fix
        if fix and (fix.get("entry"), fix.get("sha"), fix["status"]) != (f.get("entry"), f.get("sha"), f.get("status")):
            self.follow_fix(fix)
            case.refresh(case.it)

    def follow_fix(self, fix: dict[str, Any]) -> None:
        case = self.case
        f, it = case.f, case.it
        if fix["status"] == "landed" and f.get("status") != "landed":
            # VERIFICATION STARTS WHEN THE FIX LANDS: the state's deadline (and red_fix_since) run from here, never
            # from the hours it waited in the queue behind a red gate
            landed = {**f, **fix, "verify_since": case.t} if f.get("status") in FIX_OPEN else {**f, **fix}
            case.it = red_move(case.store, it, "fix-pending", f"{case.what}: fix {fix.get('entry') or fix.get('sha')} landed "
                                                              f"({str(fix.get('sha'))[:10]}): verifying", data={"fix": landed})
        else:  # another change is the fix now: its own record, never the last one's fields (a stale `linked`)
            case.store.update_item("red", it["id"], it["version"],
                                   {"fix": {**f, **fix} if fix.get("entry") == f.get("entry") else fix})
            case.it = case.store.item("red", it["id"])
