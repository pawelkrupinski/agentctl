# agentctl, part `changecancel`: who may cancel a queued change, and the cancel itself: its holds and lease released, its lander told
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, NamedTuple, Optional
from agentctl.timefmt import iso_at
from agentctl.statemachines import change_event
from agentctl.queueslots import release_checker_lease, set_change
from agentctl.waitingcancel import cancel_entry_remote, cancel_text, stop_checker


class Canceller(NamedTuple):
    """Who runs `land cancel`: the worktree it runs in, the Claude session, and whether the owner's flag (`--owner`) is given."""
    worktree: Optional[str]
    session: Optional[str]
    owner: bool


def _same_dir(a: Optional[str], b: Optional[str]) -> bool:
    return bool(a and b and os.path.realpath(a) == os.path.realpath(b))


def cancel_authority(who: Canceller, data: dict[str, Any]) -> Optional[str]:
    """How the canceller may cancel the change whose record is `data` (worktree, session): `its own worktree`, `its own
    session`, `the owner` (the flag), else None. A cancel is the change's lander's to make (2026-12-04: a redundant entry
    could be withdrawn by anybody, or by nobody)."""
    if _same_dir(who.worktree, data.get("worktree")):
        return "its own worktree"
    if who.session and who.session == data.get("session"):
        return "its own session"
    return "the owner" if who.owner else None


def cancel_refusal(who: Canceller, eid: str, state: str, data: dict[str, Any]) -> tuple[str, str]:
    """(authority, "") when the change may be cancelled; else ("", why not): mid-push (it ends by its own verdict), or not the
    canceller's (and how the owner overrides)."""
    if state == "pushing":
        return "", f"{eid} is mid-push: it ends by its own verdict (landed, or back to checked); cancel it after"
    by = cancel_authority(who, data)
    if by is None:
        return "", (f"{eid} belongs to {data.get('worktree') or 'another worktree'}: only its own worktree or session cancels it "
                    f"(run `land cancel` there), or the owner with `--owner`")
    return by, ""


def cancel_entry(st: Any, d: str, e: dict[str, Any], by: str, why: Optional[str] = None) -> None:
    """An open entry cancelled by `by`: its state, the holds naming it (set_change), its remote run, its checker and its checker
    lease released, and the `change-cancelled` record to its lander."""
    line = cancel_text(e["id"], by, why)
    set_change(st, d, e, "cancelled", cause="agent", event=change_event(e, line, code=0, record="change-cancelled"),
               why=f"cancelled by {by} through `agentctl land cancel`" + (f": {why}" if why else ""), decided=iso_at(st.clock()))
    cancel_entry_remote(st, e, "its queue entry was cancelled")
    stop_checker(e)
    release_checker_lease(st, e["id"])
