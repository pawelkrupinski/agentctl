# agentctl, part `redleaseowner`: the lease-end stage that goes to the owner: a vault ask, a decision
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import RED_PRIMARY
from agentctl.redask import red_decision
from agentctl.redleaseattempt import LeaseAttempt
from agentctl.redvault import red_vault_block
from agentctl.redvaultask import vault_ask_ns, vault_ask_unfounded
from agentctl.reddecision import red_decision_needed
from agentctl.redownerblock import red_ask_route, red_decision_block
from agentctl.reddecisionfailed import red_decision_failed
from agentctl.verdict import FixerVerdict, VerdictKind, parse_verdict, verdict_kind


def red_vault_ask(store: Any, it: Any, upd: dict[str, Any], ns: str, out: str, t: float, o_r: str | None) -> Any:
    """A fixer's vault ask: the red waits on vault ns (red_vault_block) -- unless it names no secret read that failed
    in a repo that does not sign (redvault.py vault_ask_unfounded): then it goes back to its fixer, saying why."""
    unfounded = vault_ask_unfounded(o_r or RED_PRIMARY, out, ns)
    if unfounded:
        return red_ask_route(store, it, upd, unfounded, out)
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
        h, out, d, kind = e.h, e.out, e.d, verdict_kind(e.out)
        decide = self.owner_ask(parse_verdict(out))
        vault = vault_ask_ns(decide or (out if kind == VerdictKind.BLOCKED_ON_OWNER else ""))
        if vault:  # ITS ONE ASK IS A VAULT UNLOCK
            return red_vault_ask(e.store, e.it, e.upd, vault, out, e.t, d.get("repo"))
        failed = kind in (VerdictKind.NOT_LANDED, VerdictKind.GAVE_UP, VerdictKind.DIAGNOSED)
        if red_decision(d) and failed:  # THE OWNER'S DECIDED ACTION FAILED: told
            return red_decision_failed(e.store, e.it, e.upd, h["outcome"], e.t)
        return red_decision_block(e.store, e.it, e.upd, decide, e.t) if decide else None

    def owner_ask(self, verdict: FixerVerdict | None) -> str | None:
        """What the verdict asks of the owner: a DIAGNOSED's decision, a GAVE UP's ask, else None."""
        diagnosed = verdict is not None and verdict.kind == VerdictKind.DIAGNOSED
        decide = red_decision_needed(self.ended.d, self.ended.h) if diagnosed else None
        if not decide and verdict and verdict.asks_owner:
            decide = self.gave_up_ask(verdict)
        return decide

    def gave_up_ask(self, verdict: FixerVerdict) -> str:
        """The owner's ask in a GAVE UP verdict, its own words (and the category it names); its words before the ask are
        the diagnosis the owner reads. Routed back (red_ask_route), it counts as the attempt it was."""
        upd = self.ended.upd
        upd["gave_up_ask"] = True
        if not verdict.decide:
            return verdict.body
        upd["diagnosis"] = verdict.cause[:600]
        return verdict.decide.asked
