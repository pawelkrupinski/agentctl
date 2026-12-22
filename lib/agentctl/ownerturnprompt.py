# agentctl, part `ownerturnprompt`: what an owner's next turn starts with: the session it resumes and its prompt
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.fixersession import bg_resumable
from agentctl.redrecord import red_active, red_what
from agentctl.redask import red_decision
from agentctl.redland import sync_brief
from agentctl.fixerprompt import fixer_prompt
from agentctl.ports import ItemStore


def owner_resume_target(rec: dict[str, Any]) -> str | None:
    """The session the owner's next turn resumes: its recorded one when that holds a conversation (fixer.bg_resumable),
    else the last one that did (`resumable`, kept here), else None -- a fresh session, never a resume claude refuses."""
    for sid in (rec.get("session"), rec.get("resumable")):
        if sid and bg_resumable(sid):
            rec["resumable"] = sid
            return sid
    rec.pop("resumable", None)
    return None


def red_brief(d: Any) -> Any:
    """The fixer_prompt fields of a red's data."""
    return {"workflow": d.get("workflow"), "job": d.get("job") or (d.get("jobs") or ["?"])[0], "jobs": d.get("jobs"),
            "kind": d.get("kind") or "test", "line": d.get("line"), "run": d.get("last_run") or {}, "key": d.get("key"),
            "refuted": d.get("refuted"), "predicts": d.get("predicts"), "flake": d.get("red_kind") == "flake",
            "diagnosis": d.get("diagnosis"), "prior_work": d.get("prior_work"), "old_note": d.get("old_note"),
            "decision": red_decision(d)}


def owner_turn_prompt(fam: str, rec: dict[str, Any], st: ItemStore, names: list[str], first: bool, resumed: bool = False,
                      handover: str | None = None) -> str | None:
    """The turn's prompt: the first red's task (fixer_prompt) in the owner's voice, every red of the turn listed. A
    resumed session (its wrapper restarted) is told to continue, never to start over; a fresh one past its predecessor's
    context limit (sessionroll) gets the handover instead."""
    active = red_active(st)
    its = [active[n.split("/", 1)[1]] for n in names if n.split("/", 1)[1] in active]
    reds = [f"{red_what(i['data'])} (red {i['data'].get('key')}): {str(i['data'].get('line') or '')[:160]}" for i in its]
    if not its:
        return None
    u = red_brief(its[0]["data"])
    return fixer_prompt(u, rec["worktree"], sync_brief(), handover or owner_turn_note(rec, first, resumed),
                        owner={"family": fam, "notebook": rec["notebook"], "reds": reds})


def owner_turn_note(rec: dict[str, Any], first: bool, resumed: bool) -> str | None:
    """The prompt's note: a resumed session continues, a first turn has none, a next turn reads its inbox."""
    if resumed:
        return ("RESUMED AFTER A RESTART, NEVER START OVER: your wrapper restarted (" + str(rec.get("last_end") or
                "it had died")[:200] + "); you are the SAME session, in the same worktree, with your notebook and "
                "your context: continue from where you left off (your notebook's `what is left`, your commits, the CI "
                "runs you started). The reds above are yours again; read RED-INBOX.md, then go on.")
    if first:
        return None
    return ("NEXT TURN: the reds above are new or offered to you again (a previous verdict did not "
            "clear them): read RED-INBOX.md and your notebook, then go on.")
