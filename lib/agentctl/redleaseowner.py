# agentctl, part `redleaseowner`: the lease-end stages that go to the owner: a vault ask, a decision, an agentctl defect, a crash loop
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.escalationtable import OWNER_SIGNALS
from agentctl.redknobs import knob_red_crash_loop
from agentctl.repos import RED_PRIMARY, red_repo_of
from agentctl.redrecord import red_what
from agentctl.redask import red_decision
from agentctl.fixeroutcome import GAVE_UP_DECIDE
from agentctl.ask import DECISION_FAILED, red_decision_failed
from agentctl.redleaseattempt import LeaseAttempt
from agentctl.redcrash import (
    AGENTCTL_DEFECT_CAUSE, RED_DECIDE, crash_cause, red_ask_route, red_blamed_issue, red_crash_loop, red_crash_streak,
    red_decision_block, red_decision_needed, red_harness_block)
from agentctl.redvault import red_vault_block, vault_ask_ns, vault_ask_unfounded


def red_vault_ask(store: Any, it: Any, upd: dict[str, Any], ns: str, out: str, t: float, o_r: str | None) -> Any:
    """A fixer's vault ask: the red waits on vault ns (red_vault_block) -- unless it names no secret read that failed
    in a repo that does not sign (redvault.py vault_ask_unfounded): then it goes back to its fixer, saying why."""
    unfounded = vault_ask_unfounded(o_r or RED_PRIMARY, out, ns)
    if unfounded:
        return red_ask_route(store, it, upd, unfounded, out, t)
    return red_vault_block(store, it, upd, ns, out, t)


class LeaseOwnerStages:
    """The stages of a red's lease end that go to the owner or to agentctl's own defects: a vault ask, a decision, a
    defect its fixer blamed, a crash loop. Each answers what the tick did, or None for the next."""

    def __init__(self, ended: LeaseAttempt) -> None:
        self.ended = ended

    def needs_owner(self) -> list[str] | None:
        """THE FIXER NEEDS THE OWNER: its one ask is a vault unlock (a wait agentctl checks itself), the owner's decided
        action failed (told), or a decision (one WAITING ON YOU, never offered to the next fixer meanwhile)."""
        e = self.ended
        h, out, d = e.h, e.out, e.d
        decide = red_decision_needed(d, h) if out.startswith("DIAGNOSED:") else None
        if not decide and GAVE_UP_DECIDE.match(out):
            decide = self.gave_up_ask()
        vault = vault_ask_ns(decide or (out if out.startswith("BLOCKED ON OWNER") else ""))
        if vault:  # ITS ONE ASK IS A VAULT UNLOCK
            return red_vault_ask(e.store, e.it, e.upd, vault, out, e.t, d.get("repo"))
        if red_decision(d) and DECISION_FAILED.match(str(h["outcome"])):  # THE OWNER'S DECIDED ACTION FAILED: told
            return red_decision_failed(e.store, e.it, e.upd, h["outcome"], e.t)
        return red_decision_block(e.store, e.it, e.upd, decide, e.t) if decide else None

    def gave_up_ask(self) -> str:
        """The owner's ask in a GAVE UP verdict, its own words (and the category it names); its words before the ask are
        the diagnosis the owner reads. Routed back (red_ask_route), it counts as the attempt it was."""
        out, upd = self.ended.out, self.ended.upd
        m = RED_DECIDE.search(out)
        upd["gave_up_ask"] = True
        if not m:
            return re.sub(r"^\W*GAVE UP:\s*", "", out).strip()
        upd["diagnosis"] = re.sub(r"^\W*GAVE UP:\s*", "", out[:m.start(1) if m.group(1) else m.start(2)])
        upd["diagnosis"] = re.sub(r"[;\s]*decide\s*$", "", upd["diagnosis"]).strip()[:600]
        return (m.group(1) or "") + m.group(2).strip()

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

    def crash_loop(self) -> list[str] | None:
        e = self.ended
        streak = red_crash_streak({**e.d, **e.upd})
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
