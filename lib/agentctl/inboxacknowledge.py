# agentctl, part `inboxacknowledge`: the inbox acknowledge command
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.timefmt import argparse
from agentctl.core import HOME, run_cmd
from agentctl.procs import safe_cwd
from agentctl.paths import claude_session_id
from agentctl.fixerrecords import agent_name
from agentctl.filelog import file_event, note_events
from agentctl.alertroute import alert_audience
from agentctl.inboxentry import ack_inbox_entries


def entries_of_audience(entries: list[dict[str, Any]], audience: str | None, now: float) -> list[dict[str, Any]]:
    """The entries addressed to one of the comma-separated audiences (`all` or none: every entry)."""
    if not audience or audience == "all":
        return entries
    want = {x.strip() for x in audience.split(",") if x.strip()}
    return [e for e in entries if alert_audience(e, now) in want]


def entries_to_acknowledge(a: argparse.Namespace, entries: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    """What `--ack` may acknowledge: the entries named by ID or the caller's own, never an owner-audience entry unless
    `--audience owner` is explicit (the owner's or orchestrator's), which acknowledges every owner entry listed."""
    owners = entries_of_audience(entries, "owner", now)
    if "owner" in {x.strip() for x in (getattr(a, "audience", None) or "").split(",")}:
        return owners
    named, owner_ids = set(a.ids or ()), {e["id"] for e in owners}
    return [e for e in entries if e["id"] in named or (e["id"] not in owner_ids and own_inbox_entry(e))]


def inbox_acknowledge(a: argparse.Namespace, entries: list[dict[str, Any]], now: float) -> None:
    mine = entries_to_acknowledge(a, entries, now)
    ack_inbox_entries([e["id"] for e in mine])
    note_events([file_event("inbox", e["id"], "unread", "acked", "agent", at=now, key="acked") for e in mine])
    left = len(entries) - len(mine)
    print(f"inbox: acknowledged {len(mine)} entr{'y' if len(mine) == 1 else 'ies'}"
          + (f"; {left} left unread for the agents they belong to (`--audience owner --ack` acks the owner's)" if left else ""))


def caller_identity():
    """(session, worktree, agent name) of the process running agentctl: its Claude session, the git worktree of its cwd
    (None outside one, or at $HOME), its agent name (agent_name)."""
    here = safe_cwd()
    r = run_cmd(["git", "-C", here, "rev-parse", "--show-toplevel"]) \
        if os.path.isdir(here) else None
    top = os.path.realpath(r.stdout.strip()) if r is not None and r.returncode == 0 and r.stdout.strip() else None
    if top in (os.path.realpath(HOME), "/"):
        top = None
    return claude_session_id(), top, agent_name()


def _inside_worktree(e: Any, top: str) -> bool:
    """Inbox entry e names a path (its cwd, its owner's `@<path>`) inside the worktree `top`."""
    for p in (e.get("cwd"), str(e.get("owner") or "").partition("@")[2]):
        if p and os.path.isabs(p):
            p = os.path.realpath(p)
            if p == top or p.startswith(top.rstrip("/") + "/"):
                return True
    return False


def own_inbox_entry(e: dict[str, Any], who: tuple[str | None, str | None, str | None] | None = None) -> bool:
    """Whether inbox entry e is the caller's: its session's, from inside its worktree, or its agent name's."""
    session, top, name = who or caller_identity()
    return bool(session and e.get("owner") == session) or bool(name and e.get("agent") == name) \
        or bool(top and _inside_worktree(e, top))
