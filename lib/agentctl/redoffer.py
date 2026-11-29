# agentctl, part `redoffer`: a red's offer: its deadline by tier, the line to its author and the family's tell
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.timefmt import ts
from agentctl.redknobs import knob_red_join_idle
from agentctl.blameknobs import knob_blame_max
from agentctl.allowedpaths import allowed_path
from agentctl.agewords import fmt_age
from agentctl.paths import tilde
from agentctl.redrecord import red_what
from agentctl.leases import lease_meta
from agentctl.redask import red_decision
from agentctl.red import RED_OFFER, decided_revert, red_move, red_offer_class, red_put_offer, red_tier


def _offer_deadline(store: Any, d: dict[str, Any], tier: str) -> Any:
    """Seconds an offer of this tier waits for a taker."""
    deadline = RED_OFFER["author"] if tier == "author" else RED_OFFER[red_offer_class(d)]
    if tier == "blame":  # waits for its culprit, at most BLAME_MAX: never escalated UNCLAIMED meanwhile
        return max(60, float((d.get("blame") or {}).get("since") or 0) + knob_blame_max()
                   - store.clock() + 60)
    return deadline


def _author_verdict(d: dict[str, Any], deadline: Any) -> str:
    """The line addressed to the change's recorded author (the projector writes it to their inbox)."""
    a = d["author"]
    return (f"RED AUTHOR: {red_what(d)} contains your {', '.join(s[:9] for s in a.get('shas') or [])} "
            f"({tilde(str(a.get('worktree')))}): offered to you for {deadline // 60} min -- "
            f"`~/bin/agentctl red claim {d['key']} --worktree .` and fix it "
            f"(`Fixes-Red: {(d.get('last_run') or {}).get('number')}`); else a fixer takes it")


def _deep_offer(d: dict[str, Any], sev: dict[str, Any], verdict: str | None, escalate: bool,
                data: dict[str, Any] | None) -> tuple[dict[str, Any], str | None, dict[str, Any] | None]:
    """(severity, verdict, data) of an offer at the deep tier: an escalation, unless the owner decided the red or this
    attempt was already told (ESCALATED ONCE PER ATTEMPT: a re-offer with no new attempt -- a lease lost to infra, a red
    back from a block -- is no new escalation; 2026-11-02, #728: 58 RED ESCALATE in a day)."""
    if not verdict and not escalate:
        if red_decision(d) or d.get("deep_told") == int(d.get("attempts") or 0):
            return {"severity": "info"}, verdict, data
    verdict = verdict or f"RED ESCALATE: {red_what(d)} still red after {d.get('attempts')} attempts: a deep investigation is offered"
    return sev, verdict, {**(data or {}), "deep_told": int(d.get("attempts") or 0)}


def _offer_terms(d: dict[str, Any], tier: str, deadline: Any, escalate: bool, quiet: bool, verdict: Any,
                 data: Any) -> tuple[dict[str, Any], dict[str, Any], Any, Any]:
    """(severity, audience, verdict, data) the tier gives an offer: the author's own line and audience, the deep tier's
    escalation, else what the caller said."""
    sev: dict[str, Any] = {"severity": "escalate"} if escalate or tier == "deep" else {"severity": "info"} if quiet else {}
    aud = {"audience": {k: v for k, v in (d.get("author") or {}).items() if k in ("worktree", "session")}} \
        if tier == "author" else {}
    if tier == "author":
        verdict = _author_verdict(d, deadline)
    elif tier == "deep":
        sev, verdict, data = _deep_offer(d, sev, verdict, escalate, data)
    return sev, aud, verdict, data


def red_offer(store: Any, it: dict[str, Any], text: str, data: dict[str, Any] | None = None, repo: Any = None,
              escalate: bool = False, verdict: Any = None, tail: Any = None, quiet: bool = False) -> Any:
    """Into `offered`, with its tier from the ladder, its deadline and its offer (the picture a taker gets). quiet: a
    re-offer that is no escalation (its culprit decided: blame.py)."""
    d = {**it["data"], **(data or {})}
    tier = red_tier(d, d.get("culprit"), store.clock())
    if tier == "revert" and not d.get("culprit"):  # the owner's decided revert (decided_revert): its commit is the culprit
        d["culprit"] = decided_revert(d, store.clock())
        data = {**(data or {}), "culprit": d["culprit"]}
    deadline = _offer_deadline(store, d, tier)
    sev, aud, verdict, data = _offer_terms(d, tier, deadline, escalate, quiet, verdict, data)
    if verdict:
        sev["refs"] = {"key": d.get("key"), "run": (d.get("last_run") or {}).get("number"), "workflow": d.get("workflow"),
                       "verdict": verdict, "tail": tail or [d.get("line") or ""], "command": "red"}
    it = red_move(store, it, "offered", text, data={**(data or {}), "tier": tier}, deadline_s=deadline, **sev, **aud)
    red_put_offer(store, it)
    return it


def red_family_tell(row, pic, fam):
    """Tell the family's fixer a red was added to its lease: a line in RED-INBOX.md in its worktree."""
    wt = lease_meta(row).get("worktree")
    if not wt or not os.path.isdir(wt) or not allowed_path(wt):
        return False
    with open(os.path.join(wt, "RED-INBOX.md"), "a") as f:
        f.write(family_tell_text(pic, fam))
    return True


def family_tell_text(pic: Any, fam: Any) -> str:
    """The RED-INBOX.md line telling a family's fixer red `pic` is its too."""
    jobs = ", ".join(str(j) for j in pic.get("jobs") or [pic.get("job")] if j)
    return (f"{ts()} RED FAMILY {fam}: {pic.get('workflow')} #{(pic.get('run') or {}).get('number')} [{jobs}] "
                f"(red {pic.get('key')}) is YOURS too, held under your lease: {str(pic.get('line') or '')[:300]} -- "
                f"`agentctl ci-why {(pic.get('run') or {}).get('databaseId')}`; land its fix with `Fixes-Red: "
                f"{(pic.get('run') or {}).get('number')}`. Show progress on it within "
                f"{fmt_age(knob_red_join_idle())} (a commit carrying that trailer, or "
                f"`agentctl red claim {(pic.get('run') or {}).get('number')} --note \"<what>\"`), or it goes to a fixer "
                f"of its own.\n")
