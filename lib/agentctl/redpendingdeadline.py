# agentctl, part `redpendingdeadline`: a landed fix still unproven: its scheduled slot, its verifying dispatch, the give-up and the deadline
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at
from agentctl.workflows import LOCAL_FLOW
from agentctl.agewords import fmt_age
from agentctl.redrepos import verify_dispatchable
from agentctl.workflowdispatch import red_verify_dispatch
from agentctl.red import RED_FIX_RUN_START, red_fix_giveup, red_move, red_waits_for_its_run
from agentctl.redverifyruns import red_verify_plan, red_verify_run_on_way
from agentctl.redverifyslot import red_fix_since, red_verify_await, red_verify_scheduled
from agentctl.redpendingcase import PendingCase


class VerifyDeadline:
    """A landed fix still unproven. Each stage answers what the tick did (a list of lines),
    or None for the next stage."""

    def __init__(self, case: PendingCase) -> None:
        self.case = case

    def slot_wait(self) -> list[str] | None:
        """A SCHEDULED WORKFLOW'S FIX WAITS FOR ITS SLOT (red_verify_plan): a listed workflow goes on to its verify dispatch
        in this same tick, an unlisted one's tick ends here."""
        case = self.case
        d, f = case.d, case.f
        if not (not case.holds and red_waits_for_its_run(d) and "next_run_at" not in f and d.get("workflow") != LOCAL_FLOW):
            return None
        plan = red_verify_plan(case.o_r, case.repo, d.get("workflow"), float(f.get("verify_since") or f.get("at") or case.t), runs=case.runs)
        said = None
        if plan:
            said = red_verify_await(case.store, case.it, f, plan, case.t)
        else:
            case.store.update_item("red", case.it["id"], case.it["version"], {"fix": {**f, "next_run_at": None}})  # no schedule
        case.reload()
        return said if plan and not verify_dispatchable(case.repo, case.d.get("workflow")) else None

    def dispatch_due(self) -> bool:
        case = self.case
        d, f = case.d, case.f
        return bool(not case.holds and not d.get("gate") and not f.get("verify_dispatched")
                    and (case.t - float(f.get("at") or case.t) > RED_FIX_RUN_START or f.get("next_run_at"))
                    and d.get("red_kind") in ("outside",)
                    and not (f.get("next_run_at") and not verify_dispatchable(case.repo, d.get("workflow"))))  # its slot decides

    def dispatch_outside(self) -> list[str] | None:
        """The workflow dispatched to verify the fix -- unless a run holding it is already on its way: that one decides it, and
        is replaced by a dispatch only if it ends undecided."""
        case = self.case
        if not self.dispatch_due() or red_verify_run_on_way(case.o_r, case.repo, case.f, runs=case.runs):
            return None
        d, f, sha = case.d, case.f, case.sha
        line = red_verify_dispatch(case.o_r, case.repo, d.get("workflow"), sha, (d.get("last_run") or {}).get("databaseId"), case.t)
        if line.startswith("FIX UNVERIFIED: no workflow file"):  # NO RUN CAN EVER PROVE IT: offered now, never parked
            return case.unverifiable(f"its fix {sha[:10]}: {line[len('FIX UNVERIFIED: '):][:160]}")
        if line.startswith("FIX UNVERIFIED:"):  # the failing run's inputs cannot be dispatched again: said so, and the
            line += (f"; the newest decided {d.get('workflow')} run on main containing {sha[:10]} decides it "  # next
                     f"(offered again if none by {red_fix_giveup(d) // 3600} h after it landed)")  # natural run decides
        case.store.update_item("red", case.it["id"], case.it["version"], {"fix": {**f, "verify_dispatched": iso_at(case.t), "verify": line}})
        return [line]

    def give_up(self) -> Any:
        case = self.case
        t, it, d, f, sha = case.t, case.it, case.d, case.f, case.sha
        if t - red_fix_since(it) < red_fix_giveup(d):
            return None
        return case.unverifiable(f"its fix {sha[:10] or f.get('entry')} unverified for "
                                 f"{fmt_age(t - red_fix_since(it))} after it landed (no run of "
                                 f"{d.get('workflow')} proves it)")

    def verify_by_deadline(self) -> Any:
        case = self.case
        f = case.f
        if case.t >= case.it["deadline"] and f.get("verify_by") and not case.holds:
            return red_verify_scheduled(case.store, case.it, f, case.sha, case.o_r, case.repo, case.t, runs=case.runs)
        return None

    def dispatch_missed(self) -> Any:
        """A MISSED DEADLINE IS NEVER SILENT: its dispatched run never came."""
        case = self.case
        f, t = case.f, case.t
        if not (t >= case.it["deadline"] and not case.holds and str(f.get("verify") or "").startswith("dispatched")
                and not red_verify_run_on_way(case.o_r, case.repo, f, runs=case.runs)):
            return None
        return case.unverifiable(f"fix {case.sha[:10]} unverified {fmt_age(t - red_fix_since(case.it))} after "
                                 f"its verifying dispatch ({str(f.get('verify'))[:100]})")

    def deadline(self) -> list[str] | None:
        """Awaiting its workflow's next run: no one's to act on (said quietly); else escalated."""
        case = self.case
        t, it, d, f, sha = case.t, case.it, case.d, case.f, case.sha
        if t < it["deadline"]:
            return None
        awaiting = red_fix_giveup(d) > case.give_up_after()
        red_move(case.store, it, "fix-pending", f"RED {case.what}: fix {sha[:10] or f.get('entry')} unverified for "
                                                f"{fmt_age(t - it['entered_at'])}"
                 + (f" (awaiting {d.get('workflow')}'s next run)" if awaiting else ""),
                 severity="info" if awaiting else "escalate")
        return [f"{'re-deadlined' if awaiting else 'escalated'} {case.what}: fix unverified"]
