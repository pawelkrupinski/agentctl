# agentctl, part `redspawn`: starting what a red's tier says: the revert fallback or a headless fixer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Sequence
from agentctl.redrepos import red_repo_note
from agentctl.fixerland import red_dispatch
from agentctl.culpritfix import lander_spawn
from agentctl.culpritnote import blame_note
from agentctl.redtierrevert import spawn_revert
from agentctl.ports import InboxSink, RedStore


def _spawn_facts(o_r: str, pic: dict[str, Any], extra: Any) -> dict[str, Any]:
    """The red's facts a fixer or the revert fallback is started with, the run's other reds' jobs under the same fixer."""
    u: dict[str, Any] = {"workflow": pic["workflow"], "job": pic.get("job"), "jobs": pic.get("jobs"), "kind": pic.get("kind") or "test",
         "line": pic.get("line"), "run": pic.get("run") or {}, "refuted": pic.get("refuted"), "predicts": pic.get("predicts"),
         "flake": pic.get("red_kind") == "flake", "diagnosis": pic.get("diagnosis"), "key": pic["key"],
         "names": set(pic.get("names") or []), "prior_work": pic.get("prior_work"), "old_note": pic.get("old_note"),
         "history": pic.get("history") or [], "repo": pic.get("repo"), "decision": pic.get("decision")}
    u["repo_note"] = red_repo_note(o_r, u["run"])
    for x in extra:  # the run's other reds, under the same fixer
        u["jobs"] = sorted(set(u.get("jobs") or [u["job"]]) | set(x["picture"].get("jobs") or []))
    return u


def _spawn_fixer(store: Any, o_r: str, repo: str, off: dict[str, Any], took: dict[str, Any], u: dict[str, Any], extra: Any, now: float, *, inbox: InboxSink) -> Any:
    """A headless fixer of the tier: `resume` continues the last attempt's session and worktree, `deep` investigates."""
    pic, tier = off["picture"], off["tier"]
    last = (pic.get("history") or [{}])[-1]
    resume = None
    if tier == "resume":
        resume = dict(last, note=(f"YOUR FIX DID NOT FIX IT ({last.get('outcome')}): find out why, and fix it properly "
                                  f"(same rules; Fixes-Red: {u['run'].get('number')})."))
    effort = "max" if tier == "deep" else None
    if tier == "deep":
        u["diagnosis"] = red_investigation_brief(pic)
    return red_dispatch(o_r, repo, u, why=f"tier {tier}", resume=resume, effort=effort, lease=off["lease"], took=took,
                        extra=extra, store=store, inbox=inbox, now=now)


def red_spawn(store: RedStore, o_r: str, repo: str, off: dict[str, Any], took: dict[str, Any], extra: Sequence[dict[str, Any]] = (),
              *, inbox: InboxSink) -> tuple[bool, str]:
    """Start what the tier says, under the taken lease: the revert fallback, or a headless fixer (fresh worktree; the
    same session and worktree for `resume`)."""
    u = _spawn_facts(o_r, off["picture"], extra)
    now = store.clock()
    if off["tier"] == "lander":  # THE DECISION RULE's determined culprit: reverted, its lander revived (blame.py)
        return lander_spawn(store, o_r, repo, off, took, u, now, inbox=inbox)
    b = off["picture"].get("blame") or {}
    if b.get("culprit") is not None:
        u["blame_note"] = blame_note(b)
    if off["tier"] == "revert":
        return spawn_revert(store, o_r, repo, off, took, u)
    return _spawn_fixer(store, o_r, repo, off, took, u, extra, now, inbox=inbox)


def red_investigation_brief(pic: dict[str, Any]) -> str:
    verdicts = " | ".join(f"{h.get('at')}: {h.get('holder')}: {str(h.get('outcome'))[:160]}" for h in pic.get("history") or [])
    return (f"DEEP INVESTIGATION (effort max) after {pic.get('attempts')} attempts did not clear it. Failing: "
            f"`{pic.get('job')}`: {str(pic.get('line') or '')[:300]!r}. Refuted fixes: "
            f"{', '.join(x[:10] for x in pic.get('refuted') or []) or 'none'}. Attempts: {verdicts or 'none'}. Find the "
            "ROOT CAUSE they all missed and fix it in the code. A code red is never the owner's: no `red block` unless you "
            "PROVE the cause is outside the code and only the owner can act")


