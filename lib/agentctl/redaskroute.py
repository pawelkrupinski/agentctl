# agentctl, part `redaskroute`: an ask that never reaches the owner -- decided by a standing policy (its metrics confirm it) or routed back to its fixer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redoffer import red_offer
from agentctl.redrecord import red_what
from agentctl.repos import red_repo_of
from agentctl.librarypin import library_brief, library_route, unreserved_versions_cut
from agentctl.sourceevidence import StandingDecision, standing_verdict


def standing_outcome(store: Any, it: Any, upd: dict[str, Any], category: str | None, question: str) -> tuple[list[str] | None, str]:
    """(the actions, the question) of an ask: a standing decision the metrics confirm answers it (its actions), else None and
    the question, with why a text match was not decided (the evidence read) when one matched, for the owner to read.
    A LIBRARY RED's ask (librarypin.library_route) is answered by its route; any other question never names a release tag
    nobody reserved."""
    library = library_route(category, {**it["data"], **upd}, question)
    if library:
        return red_library_route(store, it, upd, library, question), question
    question = unreserved_versions_cut(question, str(({**it["data"], **upd}.get("decision") or {}).get("answer") or "")[:200])
    standing, refusal = standing_verdict(category, question)
    if standing and standing.repo and standing.repo != red_repo_of(it["data"]):
        standing, refusal = None, ""  # a decision of another repo's reds: this ask is asked as any other
    if standing:
        return red_standing_decided(store, it, upd, standing, question), question
    return None, f"{question} [agentctl did not decide it by policy {refusal}]" if refusal else question


def red_standing_decided(store: Any, it: Any, upd: dict[str, Any], standing: StandingDecision, question: str) -> list[str]:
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


def _routed_back(store: Any, it: Any, upd: dict[str, Any], note: str, line: str, said: str) -> list[str]:
    """The red goes back to its fixers (offered again, quietly) with `note` as the diagnosis, its ask withdrawn: an attempt like
    any other when the ask was a GAVE UP's, so the ladder climbs. ONE routing of an ask that is no owner's."""
    d = {**it["data"], **upd}
    extra = {"attempts": int(d.get("attempts") or 0) + 1} if upd.get("gave_up_ask") else {}
    store.close_offer(f"red:{it['id']}", "routed")
    red_offer(store, it, f"{red_what(d)}: {line}",
              data={**upd, **extra, "gave_up_ask": None, "diagnosis": note[:900], "cause": None, "block": None, "ask": None}, quiet=True)
    return [f"routed {red_what(d)}'s ask {said}"]


def red_ask_route(store: Any, it: Any, upd: dict[str, Any], why: str, words: object) -> list[str]:
    """An ask outside the owner-only categories (ask.py OWNER_ONLY) never reaches the owner: the red goes back to its
    fixers, briefed to proceed under the repo's standing rules (CLAUDE.md: root cause, test-first, never a rerun) and its
    checked-in policies, with the words it asked in as the diagnosis."""
    note = (f"{str(words)[:400]} -- NOT AN OWNER QUESTION ({why}). Proceed: make the fix the repo's standing rules "
            "dictate (CLAUDE.md: root cause, test-first, never rerun to green) and the checked-in policies answer (e.g. "
            "movies scripts/ci/lane-policy.tsv for a ci-runner lane); ask the owner only in an owner-only category, "
            "`decide[<category>]: ...` (the fixer brief)")
    return _routed_back(store, it, upd, note, f"its ask is no owner's ({why}): offered again to proceed",
                        f"back to its fixer: {why[:120]}")


def red_library_route(store: Any, it: Any, upd: dict[str, Any], library: str, words: object) -> list[str]:
    """A LIBRARY RED asked as a `publish-external` (librarypin.library_route): the library has its own release and bump route,
    so the owner is not asked; the red goes back to its fixer briefed with it."""
    note = f"{str(words)[:300]} -- {library_brief(library, red_repo_of({**it['data'], **upd}))}"
    return _routed_back(store, it, upd, note, f"a library red ({library}): offered again with the library's route",
                        f"to the {library} library's route: no owner question")


def red_decision_deferred(store: Any, it: Any, upd: dict[str, Any], words: object) -> list[str]:
    """A DECIDED red whose fixer reports "not yet" (a NOT LANDED or GAVE UP asking the owner nothing new: ask.py
    red_decision_failed) goes back to its fixer, the owner's decision kept (its brief still carries it): never "the action
    failed, decide again"."""
    note = (f"{str(words)[:400]} -- NOT YET IS NO FAILURE OF THE OWNER'S DECISION, which stands: carry it out. If the red "
            "waits on something outside it, end `WAITS ON <sha> (red <key>)` (another red's fix) or `WAITS ON <library "
            "commit> (library <name>)` (a vendored library's fix) so agentctl waits on it each tick; ask the owner again only "
            "with `decide[<category>]: ...` in an owner-only category (the fixer brief)")
    return _routed_back(store, it, upd, note, "not yet, its decision stands: offered again to carry it out",
                        "back to its fixer: not yet, the decision stands")
