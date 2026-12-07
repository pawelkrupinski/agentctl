# agentctl, part `redaskroute`: an ask that never reaches the owner -- decided by a standing policy (its metrics confirm it) or routed back to its fixer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redoffer import red_offer
from agentctl.redrecord import red_what
from agentctl.repos import red_repo_of
from agentctl.sourceevidence import StandingDecision, standing_verdict


def standing_outcome(store: Any, it: Any, upd: dict[str, Any], category: str | None, question: str,
                     t: float) -> tuple[list[str] | None, str]:
    """(the actions, the question) of an ask: a standing decision the metrics confirm answers it (its actions), else None and
    the question, with why a text match was not decided (the evidence read) when one matched, for the owner to read."""
    standing, refusal = standing_verdict(category, question)
    if standing and standing.repo and standing.repo != red_repo_of(it["data"]):
        standing, refusal = None, ""  # a decision of another repo's reds: this ask is asked as any other
    if standing:
        return red_standing_decided(store, it, upd, standing, question, t), question
    return None, f"{question} [agentctl did not decide it by policy {refusal}]" if refusal else question


def red_standing_decided(store: Any, it: Any, upd: dict[str, Any], standing: StandingDecision, question: str,
                         t: float) -> list[str]:
    """A fixer's ask the owner already decided (standingdecision.py): the red goes back to its fixer briefed with the policy,
    and the owner gets one POLICY DECIDED notice instead of a question (nothing waits on him)."""
    d = {**it["data"], **upd}
    notice = (f"POLICY DECIDED [{standing.id}]: {red_what(d)} -- {' '.join(str(question).split())[:300]}; decided by "
              f"{standing.decided} ({standing.policy}); its fixer is dispatched with the policy, nothing to answer")
    note = f"{standing.brief} (DECIDED BY POLICY {standing.id}, {standing.decided}, {standing.policy}; asked: {str(question)[:300]})"
    store.close_offer(f"red:{it['id']}", "routed")
    red_offer(store, it, f"{red_what(d)}: decided by policy {standing.id}: offered to proceed", escalate=True, verdict=notice,
              data={**upd, "gave_up_ask": None, "diagnosis": note[:900], "cause": None, "block": None, "ask": None})
    return [f"decided {red_what(d)} by policy {standing.id}: its fixer proceeds, the owner told"]


def red_ask_route(store: Any, it: Any, upd: dict[str, Any], why: str, words: object, t: float) -> list[str]:
    """An ask outside the owner-only categories (ask.py OWNER_ONLY) never reaches the owner: the red goes back to its
    fixers, briefed to proceed under the repo's standing rules (CLAUDE.md: root cause, test-first, never a rerun) and its
    checked-in policies, with the words it asked in as the diagnosis -- an attempt like any other, so the ladder climbs."""
    d = {**it["data"], **upd}
    note = (f"{str(words)[:400]} -- NOT AN OWNER QUESTION ({why}). Proceed: make the fix the repo's standing rules "
            "dictate (CLAUDE.md: root cause, test-first, never rerun to green) and the checked-in policies answer (e.g. "
            "movies scripts/ci/lane-policy.tsv for a ci-runner lane); ask the owner only in an owner-only category, "
            "`decide[<category>]: ...` (the fixer brief)")
    extra = {"attempts": int(d.get("attempts") or 0) + 1} if upd.get("gave_up_ask") else {}
    store.close_offer(f"red:{it['id']}", "routed")
    red_offer(store, it, f"{red_what(d)}: its ask is no owner's ({why}): offered again to proceed",
              data={**upd, **extra, "gave_up_ask": None, "diagnosis": note[:900], "cause": None, "block": None,
                    "ask": None}, quiet=True)
    return [f"routed {red_what(d)}'s ask back to its fixer: {why[:120]}"]
