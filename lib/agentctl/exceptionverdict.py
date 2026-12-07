# agentctl, part `exceptionverdict`: the exception review's answers written: a reviewer's verdict on its review with the owner's notice, a REWORK sent to its lander or a fixer, a lander's `rework ack`
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# exceptionreview.py opens the reviews; this is what answers them. `agentctl exception verdict <review> <sha>
# ACCEPT|REWORK --why ... [--fix ...]` (the reviewer, once per commit; exceptioncli.py): read once -- the review, the
# commit's lander (the lander records) and whether its session lives (its claude pid on this machine) --, decide
# (exceptionescapes.py: the refusal, verdict_action), then write: the verdict on the review item with the owner's
# NOTICE as its event (`EXCEPTION REVIEWED: ...`, audience owner, info: a notice, not a question), the review
# `decided` once every commit has one (its condition's probe then passes), and for a REWORK a `rework` item -- its
# lander and orchestrator told like a revert's (reverts.py revert_who) while the lander lives, else `fixing` at once
# (the tick asks for its fixer: exceptionreview.py fixer_conditions).

from typing import Any, Callable, Optional

from agentctl.statemachines import StaleVersion
from agentctl.lander import lander_name
from agentctl.reverts import revert_who
from agentctl.exceptionescapes import (
    TO_FIXER, TO_RECORD, by_prefix, decided_cases, rework_texts, short, undecided, verdict_action, verdict_notice,
    verdict_refusal)
from agentctl.exceptionitems import REVIEW, REVIEW_OPEN, REWORK_ITEM, REWORK_OPEN
from agentctl.exceptionreview import send_to_fixer

LanderRead = Callable[[str], tuple[Optional[dict[str, Any]], bool]]   # main sha -> (its lander, whether its session lives)


# ---------------------------------------------------------------- the writes
def notice_event(text: str, dedupe: str, alert_item: str) -> dict[str, Any]:
    return {"kind": "exception.verdict", "text": text, "severity": "info", "audience": {"to": "owner"},
            "dedupe": dedupe, "refs": {"verdict": text, "command": "exception", "exit": 0, "alert_item": alert_item}}


def tell_lander(store: Any, iid: str, d: dict[str, Any]) -> None:
    """The REWORK entry to the lander's session and the REWORK NOTICE to its orchestrator (reverts.py's two audiences)."""
    lander_text, orchestrator_text = rework_texts(iid, d, lander_name(d.get("lander")))
    aud, orchestrator = revert_who(d.get("lander"))
    v = int(store.item(REWORK_ITEM, iid)["version"])
    refs = {"command": "rework", "exit": 1}
    if aud:
        v = store.transition(REWORK_ITEM, iid, "open", v, event={
            "cause": "agent", "kind": "rework.notice", "text": lander_text, "severity": "info", "audience": aud,
            "dedupe": f"rework:{iid}:lander", "refs": {**refs, "verdict": lander_text, "alert_item": f"rework:{iid}"}})
    store.transition(REWORK_ITEM, iid, "open", v, event={
        "cause": "agent", "kind": "rework.notice", "text": orchestrator_text, "severity": "info",
        "audience": {"to": "owner", **({"session": orchestrator} if orchestrator else {})}, "dedupe": f"rework:{iid}:owner",
        "refs": {**refs, "verdict": orchestrator_text, "alert_item": f"rework-owner:{iid}"}})


def open_rework(store: Any, case: dict[str, Any], decision: dict[str, Any], action: str, t: float) -> str:
    """The sent-back commit's `rework` item: its lander told (TO_LANDER), or straight to a fixer (TO_FIXER)."""
    iid = f"rw-{case['sha'][:12]}"
    if store.item(REWORK_ITEM, iid):
        return f"rework {iid}: open already"
    d: dict[str, Any] = {"sha": case["sha"], "subject": case["subject"], "escapes": case["escapes"], "why": decision["why"],
         "fix": decision["fix"], "review": decision["review"], "lander": decision["lander"], "opened_at": t}
    it = store.put_item(REWORK_ITEM, iid, "open", d)
    if action == TO_FIXER:
        return send_to_fixer(store, it, "its lander's session is gone")
    tell_lander(store, iid, d)
    return f"rework {iid}: sent to {lander_name(d['lander'])}"


def record_verdict(store: Any, rid: str, sha: str, decision: dict[str, Any], action: str, t: float) -> str:
    """Write a decided verdict: on the review (decided once every commit has one) with the owner's notice as its event,
    then the rework a REWORK opens. A review moved meanwhile (another verdict) is read again."""
    for _ in range(3):
        it = store.item(REVIEW, rid)
        cases = decided_cases(it["data"]["cases"], sha, decision)
        case = next(c for c in cases if c["sha"] == sha)
        text = verdict_notice(case, decision["verdict"], decision["why"], decision["fix"], action, lander_name(decision["lander"]))
        try:
            store.transition(REVIEW, rid, "reviewing" if undecided(cases) else "decided", it["version"], data={"cases": cases},
                             event={"cause": "agent", **notice_event(text, f"exception:{rid}:{sha}", f"exception:{rid}:{short(sha)}")})
        except StaleVersion:
            continue
        return text if action == TO_RECORD else f"{text}\n{open_rework(store, case, decision, action, t)}"
    raise StaleVersion(f"review {rid}: still moving")


def give_verdict(store: Any, a: Any, t: float, by: str, lander_read: LanderRead) -> tuple[int, str]:
    """`agentctl exception verdict`: read the review and (a REWORK) the commit's lander, decide, record. (exit, message)"""
    review = by_prefix(store.items(REVIEW, list(REVIEW_OPEN)), "id", a.review)
    if review is None or review["state"] != "reviewing":
        return 1, f"exception verdict: no review being reviewed has the id {a.review}"
    case = by_prefix(review["data"]["cases"], "sha", a.sha)
    why, fix = (a.why or "").strip(), (a.fix or "").strip()
    refusal = verdict_refusal(case, a.verdict, why, fix)
    if refusal or case is None:
        return 1, f"exception verdict: {refusal}"
    lander, lives = lander_read(case["sha"]) if a.verdict != "ACCEPT" else (None, False)
    action = verdict_action(a.verdict, lives)
    decision = {"verdict": a.verdict, "why": why, "fix": fix, "by": by, "at": t, "review": review["id"], "lander": lander}
    return 0, record_verdict(store, review["id"], case["sha"], decision, action, t)


def rework_ack(store: Any, ref: str, how: str, note: str, by: str, t: float) -> tuple[int, str]:
    """The lander's (or its orchestrator's) answer to a rework: `rework` takes it back up (open -> taken: a fixer waits
    REWORK_TAKEN_MAX), `drop` closes it (acked, the owner told why)."""
    it = by_prefix(store.items(REWORK_ITEM, list(REWORK_OPEN)), "id", ref)
    if it is None:
        return 1, f"rework {ref}: no open rework with that id"
    to = "acked" if how == "drop" else "taken"
    if to == "taken" and it["state"] != "open":
        return 1, f"rework {it['id']}: {it['state']} already"
    text = (f"REWORK NOTICE: rework {it['id']} ({short(it['data']['sha'])}) {'dropped' if how == 'drop' else 'taken back'} "
            f"by {by}" + (f": {note}" if note else ""))
    store.transition(REWORK_ITEM, it["id"], to, it["version"], data={"acked_by": by, "how": how, "note": note, "closed_at": t},
                     event={"cause": "agent", "text": text, "severity": "info", "audience": {"to": "owner"},
                            "refs": {"verdict": text, "command": "rework", "exit": 0, "alert_item": f"rework-owner:{it['id']}"}})
    return 0, text
