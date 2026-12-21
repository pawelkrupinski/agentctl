# agentctl, part `redfixview`: how a red whose fix is pending reads: its fix unproven, waiting, verifying, landed or queued
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from collections.abc import Callable
from typing import Any
from agentctl.timefmt import hhmmz
from agentctl.redverifyslot import awaiting_nightly, awaiting_run
from agentctl.redknobs import knob_red_fix_giveup
from agentctl.redfixread import FIX_OPEN
from agentctl.redwaits import RED_WAITS_ON
from agentctl.librarypin import RED_WAITS_PIN
from agentctl.redgatelabels import gate_own_red_label, gate_red_now_label


class FixPendingView:
    """How one fix-pending red reads (`d`: its data, `it`: its item, `t`: now, `rec`: the recurring note, `hhmm`: a time of day): (text, short), a method per state of its fix."""

    def __init__(self, d: dict[str, Any], it: dict[str, Any], t: float, rec: str, hhmm: Callable[[float], str]) -> None:
        self.d, self.it, self.t, self.rec, self.hhmm = d, it, t, rec, hhmm

    def read(self) -> tuple[str, str]:
        d, rec = self.d, self.rec
        f = d.get("fix") or {}
        if f.get("unproven"):  # A FIX WITH NO REPLAY KEEPS ITS FIXER (red.py)
            return (f"fix-unproven: {f.get('entry') or str(f.get('sha'))[:9]} ({f.get('status')}) carries no replay; "
                    f"{d.get('holder') or 'its holder'} keeps it until a {d.get('workflow')} run decides it{rec}",
                    f"fix-unproven {str(f.get('sha') or f.get('entry') or '')[:7]}")
        status = f.get("status")
        reader = {"landed": self.fix_landed, RED_WAITS_ON: self.fix_waits_on, RED_WAITS_PIN: self.fix_waits_pin, "verify": self.fix_verifying}.get(status or "")
        if reader:
            return reader(f)
        if status in FIX_OPEN:  # queued, not landed: nothing has tested it yet -- it holds the red
            return self.fix_queued(f)
        return f"fix {f.get('entry')} {status} (Fixes-Red){rec}", f"fix {status}"

    def fix_waits_on(self, f: dict[str, Any]) -> tuple[str, str]:
        return (f"waits on red {f.get('red')}'s fix {str(f.get('sha'))[:10]}: verified against the next "
                f"{self.d.get('workflow')} run once main has it{self.rec}",
                f"waits on red {f.get('red')}'s fix {str(f.get('sha'))[:10]}")

    def fix_waits_pin(self, f: dict[str, Any]) -> tuple[str, str]:
        said = str(f.get("said") or f"waiting on library pin: fix {str(f.get('commit'))[:7]}")
        return f"{said}; re-run on {self.d.get('workflow')} once the pin contains it{self.rec}", said

    def fix_verifying(self, f: dict[str, Any]) -> tuple[str, str]:
        giveup = self.hhmm(self.it["entered_at"] + knob_red_fix_giveup())
        return (f"verifying: the next decided {self.d.get('workflow')} run says whether it is fixed ({f.get('verify') or 'awaiting it'}); "
                f"offered again if none by {giveup}{self.rec}", "verifying")

    def fix_landed(self, f: dict[str, Any]) -> tuple[str, str]:
        d, it, rec = self.d, self.it, self.rec
        sha, before_deadline = str(f.get("sha")), self.t < float(it["deadline"])
        if str(f.get("verify") or "").startswith("dispatched") and before_deadline:
            # VERIFY PROMPTLY BY DEFAULT (redverify.py): its dispatched run decides it, never the cron slot (2026-11-21, #99)
            at = str(f.get("verify_dispatched") or "")[11:16]
            return (f"fix landed in {sha[:9]}, verify run dispatched {at}Z ({d.get('workflow')}; verified by {self.verify_by(f)}){rec}",
                    f"fix {sha[:7]} verify run dispatched {at}Z")
        if f.get("next_run_at") and before_deadline:  # red_verify_plan
            return (f"fix landed in {sha[:9]}, {awaiting_run(f['next_run_at'], f.get('run_at') or f['next_run_at'])} "
                    f"({d.get('workflow')}; verified by {self.verify_by(f)}){rec}",
                    f"fix {sha[:7]} {awaiting_nightly(f['next_run_at'], f.get('run_at') or f['next_run_at'])}")
        return (f"fix landed in {sha[:9]}, awaiting a {d.get('workflow')} run containing it{rec}",
                f"fix {sha[:7]} awaiting its run")

    def verify_by(self, f: dict[str, Any]) -> str:
        return hhmmz(f.get("verify_by") or self.it["deadline"])

    def fix_queued(self, f: dict[str, Any]) -> tuple[str, str]:
        # THE FIX OF THE GATE'S OWN RED lands on red (2026-10-29 19:20: convergence #2550's fix, Fixes-Red: 2527,
        # read "blocked by gate convergence #2550" -- blocked by the red it fixes)
        own = gate_own_red_label(self.d)
        if own:
            return (f"fix {f.get('entry')} landing on red (Fixes-Red), {f.get('status')}: it fixes the gate's own "
                    f"red ({own}); verified once it lands{self.rec}",
                    f"landing on red (Fixes-Red), {f.get('status')}")
        by = gate_red_now_label()
        return (f"fix {f.get('entry')} waiting to land ({f.get('status')}" + (f"; blocked by gate {by}" if by else "")
                + f"): verified once it lands (Fixes-Red){self.rec}",
                "fix waiting to land" + (f" (blocked by gate {by})" if by else ""))
