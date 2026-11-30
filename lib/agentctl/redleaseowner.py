# agentctl, part `redleaseowner`: the lease-end stage that goes to the owner: a vault ask, a decision
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.repos import RED_PRIMARY
from agentctl.redask import red_decision
from agentctl.fixeroutcome import GAVE_UP_DECIDE
from agentctl.redleaseattempt import LeaseAttempt
from agentctl.redvault import red_vault_block
from agentctl.redvaultask import vault_ask_ns, vault_ask_unfounded
from agentctl.reddecision import RED_DECIDE, red_decision_needed
from agentctl.redownerblock import red_ask_route, red_decision_block
from agentctl.ask import DECISION_FAILED, red_decision_failed


def red_vault_ask(store: Any, it: Any, upd: dict[str, Any], ns: str, out: str, t: float, o_r: str | None) -> Any:
    """A fixer's vault ask: the red waits on vault ns (red_vault_block) -- unless it names no secret read that failed
    in a repo that does not sign (redvault.py vault_ask_unfounded): then it goes back to its fixer, saying why."""
    unfounded = vault_ask_unfounded(o_r or RED_PRIMARY, out, ns)
    if unfounded:
        return red_ask_route(store, it, upd, unfounded, out, t)
    return red_vault_block(store, it, upd, ns, out, t)


class LeaseOwnerStages:
    """The stage of a red's lease end that goes to the owner: a vault ask, the owner's decided action that failed, a
    decision. It answers what the tick did, or None for the next."""

    def __init__(self, ended: LeaseAttempt) -> None:
        self.ended = ended

    def needs_owner(self) -> list[str] | None:
        """THE FIXER NEEDS THE OWNER: its one ask is a vault unlock (a wait agentctl checks itself), the owner's decided
        action failed (told), or a decision (one WAITING ON YOU, never offered to the next fixer meanwhile)."""
        e = self.ended
        h, out, d = e.h, e.out, e.d
        decide = red_decision_needed(d, h) if re.match(r"\W*DIAGNOSED:", out) else None
        if not decide and GAVE_UP_DECIDE.match(out):
            decide = self.gave_up_ask()
        vault = vault_ask_ns(decide or (out if re.match(r"\W*BLOCKED ON OWNER\b", out) else ""))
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
        upd["diagnosis"] = re.sub(r"^\W*GAVE UP:\s*", "", out[:m.start(2)])
        upd["diagnosis"] = re.sub(r"[;\s]*decide(\[[\w-]+\])?:\s*$", "", upd["diagnosis"], flags=re.I).strip()[:600]
        return (m.group(1) or "") + m.group(2).strip()
