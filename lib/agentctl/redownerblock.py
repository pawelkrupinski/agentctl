# agentctl, part `redownerblock`: a red put to the owner: its question and route, the block that waits on the answer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redknobs import knob_red_decision_block_max
from agentctl.agewords import fmt_age
from agentctl.paths import tilde
from agentctl.redrecord import red_what
from agentctl.redask import ask_refusal, ask_split, decide_cmd
from agentctl.sourceevidence import source_evidence
from agentctl.standingdecision import StandingDecision, evidence_line, evidence_refusal, source_named, standing_decision
from agentctl.redoffer import red_offer
from agentctl.rednewerprobe import red_newer_probe
from agentctl.verdict import without_decide
from agentctl.redownerask import red_owner_block
from agentctl.reddecisionlook import decision_look_command
from agentctl.redblocklease import acquire_block
from agentctl.redblockcauses import DECISION_CAUSE


def red_decision_block(store, it, upd, decide, t, category=None):
    """The red waits on the owner's decision: its block carries the diagnosis and the decision, clears itself. Only
    in an owner-only category (`[<category>] <decision>`, ask_split): any other ask is routed back (red_ask_route)."""
    cat, question = ask_split(decide)
    category = category or cat
    standing = standing_decision(category, question)
    if standing:
        source = source_named(question)
        evidence = source_evidence(source)  # read once: the words alone never decide
        refusal = evidence_refusal(source, evidence)
        if not refusal:
            return red_standing_decided(store, it, upd, standing, question, t)
        question = f"{question} [agentctl did not decide it by policy {standing.id}: {refusal}; {evidence_line(source, evidence)}]"
    why = ask_refusal(category, question)
    if why:
        return red_ask_route(store, it, upd, why, question, t)
    decide = question
    upd = {k: v for k, v in upd.items() if k != "gave_up_ask"}
    d = {**it["data"], **upd}
    key, run = d["key"], (d.get("last_run") or {}).get("number")
    diag = without_decide(str(d.get("diagnosis") or "")).strip()
    cmd = decision_look_command(d)
    until = f"a newer {d.get('workflow')} run than #{run} no longer fails this way"
    maxh = knob_red_decision_block_max()
    text = tilde(f"WAITING ON YOU: {decide[:400]} -- {red_what(d)} waits on it. Answer: `! {decide_cmd(key)}` (its fixer "
            f"is dispatched with your answer). " + (f"Why: DIAGNOSED: {diag[:400]}. " if diag else "") +
            f"Look: `{cmd}`. Auto-clears when {until}, or in {fmt_age(maxh)} (offered again)")
    probe = red_newer_probe(it, d)
    lname = acquire_block(store, it, key, f"owner:{DECISION_CAUSE}", maxh, f"decision@{int(t)}",
                          {"kind": "block", "decision": True, "cause": DECISION_CAUSE, "cmd": cmd, "probe": probe,
                           "until": until, "keys": [key], "text": text, "details": diag, "decide": decide,
                           "question": decide, "category": category, "probed_at": t})
    line = f"RED BLOCKED ON OWNER [{category}]: {text}"
    red_owner_block(store, it, line, t, data={**upd, "cause": DECISION_CAUSE, "block": lname},
                    refs={"key": key, "run": run, "workflow": d.get("workflow"), "verdict": line, "command": "red"})
    return [f"decision needed on {red_what(d)}: blocked on the owner"]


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
