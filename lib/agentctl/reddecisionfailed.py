# agentctl, part `reddecisionfailed`: the owner's decided action not done -- back on the owner only when he must answer again, else back to its fixer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redask import ask_refusal, ask_split, red_decision
from agentctl.verdict import VerdictKind, parse_verdict, verdict_kind
from agentctl.redownerblock import red_ask_route, red_decision_block
from agentctl.redaskroute import red_decision_deferred, red_library_route
from agentctl.librarypin import red_library
from agentctl.redknobs import knob_red_decision_patience


def failed_decision_question(why: str, dec: Any) -> tuple[Any, Any, Any]:
    """(own, category, asked) of a failed decision: `own` the verdict's own `decide[<category>]` clause (a DIAGNOSED's or a
    GAVE UP's: it asks the owner itself), else the category the decision was asked in and what was asked -- none for a new
    DIAGNOSED, whose cause the standing rules decide."""
    verdict = parse_verdict(why)
    diagnosed = verdict is not None and verdict.kind == VerdictKind.DIAGNOSED
    asks = verdict is not None and verdict.kind in (VerdictKind.DIAGNOSED, VerdictKind.GAVE_UP)
    own = verdict.decide if verdict is not None and asks else None
    if own:
        return own, ask_split(own.category)[0], own.words
    return None, None if diagnosed else dec.get("category"), f"{why} (asked: {dec.get('question') or ''})"


def red_decision_failed(store: Any, it: dict[str, Any], upd: dict[str, Any], why: object, t: float) -> list[str]:
    """The owner's decided action is not done. BACK ON THE OWNER ONLY WHEN HE MUST ANSWER AGAIN: the verdict asks him
    itself, in an owner-only category (its own `decide[<category>]`), or the decision is RED_DECISION_PATIENCE old and still
    not done (told once: "you decided X; the action failed: Y"). Otherwise it goes back to the fixer: a LIBRARY red
    (librarypin.red_library) to the library's route; a new ordinary cause (core #1053, 2026-11-19: a plain test race the
    standing rules decide) with the decision spent; a "not yet" -- a NOT LANDED or GAVE UP asking nothing new, the 2026-12-21
    afc0be1f2e12 bump in CI parity and its refused queue entry, four asks of the owner -- with the decision kept
    (red_decision_deferred)."""
    d = {**it["data"], **upd}
    dec = red_decision(d) or {}
    words = " ".join(str(why).split())[:400]
    own, category, asked = failed_decision_question(words, dec)
    refusal = ask_refusal(category, asked)
    if own and not refusal:  # its own owner-only question, asked as it is
        failed = {**upd, "decision": {**dec, "status": "failed", "failure": words, "failed_at": t}}
        return red_decision_block(store, it, failed, f"[{category}] {own.words.strip()}", t)
    kept = {**upd, "decision": {**dec, "failure": words, "failed_at": t}}
    library = red_library(d, words)
    if library:
        return red_library_route(store, it, kept, library, words)
    if refusal:
        done = {**upd, "decision": {**dec, "status": "done", "failure": words, "failed_at": t}}
        return red_ask_route(store, it, done, "the decided action's new cause is ordinary: the standing rules decide it"
                             if verdict_kind(words) == VerdictKind.DIAGNOSED else refusal, words)
    if t - float(dec.get("at") or 0) < knob_red_decision_patience():
        return red_decision_deferred(store, it, kept, words)
    return red_decision_stale(store, it, upd, dec, words, t, category)


def red_decision_stale(store: Any, it: Any, upd: dict[str, Any], dec: dict[str, Any], why: str, t: float, category: Any) -> list[str]:
    """The decision is RED_DECISION_PATIENCE old and its action still not done: the owner is told once, with the failure."""
    upd = {**upd, "decision": {**dec, "status": "failed", "failure": why, "failed_at": t}}
    said = (f"agentctl resumed it ({str(dec.get('answer'))[:200]!r})" if dec.get("by") == "agentctl"
            else f"you decided {str(dec.get('answer'))[:200]!r}")
    decide = (f"{said}; the action failed: {why}. Decide again (the same answer once its cause is fixed, or another; "
              f"you were asked: {str(dec.get('question') or '')[:300]})")
    return red_decision_block(store, it, upd, decide, t, category=category)
