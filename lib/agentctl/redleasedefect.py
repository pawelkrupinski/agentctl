# agentctl, part `redleasedefect`: the lease-end stages that go to agentctl's own defects: an issue its fixer blamed, a crash loop
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.escalationtable import OWNER_SIGNALS
from agentctl.redknobs import knob_red_crash_loop
from agentctl.repos import red_repo_of
from agentctl.redrecord import red_what
from agentctl.redleaseattempt import LeaseAttempt
from agentctl.redvault import red_vault_block
from agentctl.redharness import red_blamed_issue, red_harness_block
from agentctl.redcrash import crash_cause, landed_streak, red_crash_loop, red_crash_streak, red_landed_loop
from agentctl.redblockcauses import AGENTCTL_DEFECT_CAUSE
from agentctl.ports import SleepSource


class LeaseDefectStages:
    """The stages of a red's lease end that go to agentctl's own defects: an issue its fixer blamed, a crash loop. Each
    answers what the tick did, or None for the next."""

    def __init__(self, ended: LeaseAttempt, *, sleeps: SleepSource) -> None:
        self.ended, self.sleeps = ended, sleeps

    def blamed_issue(self) -> list[str] | None:
        e = self.ended
        issue = red_blamed_issue(e.store, e.out)
        if not issue:
            return None
        d, out = e.d, e.out
        red_harness_block(e.store, e.it, e.upd, issue, AGENTCTL_DEFECT_CAUSE, f"~/bin/agentctl issue --list",
                          f"a newer {d.get('workflow')} run no longer fails this way",
                          f"its fixer blamed agentctl: open agentctl issue {issue} ({out[:200]}). Offered again when the "
                          "issue is closed or a newer run decides it", e.t)
        return [f"blocked {red_what(d)} on agentctl issue {issue}"]

    def landed_loop(self) -> list[str] | None:
        e = self.ended
        streak = landed_streak({**e.d, **e.upd}, self.sleeps)
        return red_landed_loop(e.store, e.it, e.upd, streak, e.t) if len(streak) >= knob_red_crash_loop() else None

    def crash_loop(self) -> list[str] | None:
        e = self.ended
        streak = red_crash_streak({**e.d, **e.upd}, self.sleeps)
        if len(streak) < knob_red_crash_loop():
            return None
        cause = crash_cause(streak)
        if cause and OWNER_SIGNALS.search(cause):
            return self.owner_crash_loop(streak, cause)
        return red_crash_loop(e.store, e.it, e.upd, streak, e.t, same_cause=cause)

    def owner_crash_loop(self, streak: list[dict[str, Any]], cause: str) -> list[str]:
        """EVERY LAUNCH DIED AT LAUNCH OF AN OWNER-ONLY CAUSE (the vault, Touch ID): no tier and no harness fix helps, so no
        fixer is launched again -- the red waits on the vault's one lease and the owner is told once (`decide vault-<ns>`)."""
        e = self.ended
        ns = red_repo_of(e.d).rsplit("/", 1)[-1]
        upd = {**e.upd, "crash_loop": {"stage": "owner", "mark": len(e.d.get("history") or []) + 1, "at": e.t,
                                        "from": e.d.get("tier"), "launches": len(streak), "cause": cause}}
        return red_vault_block(e.store, e.it, upd, ns, f"{len(streak)} fixer launches in a row died at launch: {cause}", e.t)
