# agentctl, part `landcancel`: `land cancel`: withdrawing a queued change, through the store or this checkout's records
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.timefmt import argparse
from agentctl.core import host_role
from agentctl.paths import claude_session_id
from agentctl.waitingdir import ChangeRecords
from agentctl.changerows import change_rows
from agentctl.waitingcancel import cancel_submitted
from agentctl.changecancel import Canceller, cancel_entry, cancel_refusal


def land_cancel_command(a: argparse.Namespace, repo: str, d: str, st: Any) -> int:
    """`land cancel <id> [--owner]`: a change in any open state, withdrawn by its own worktree or session (the owner with
    the flag), never one mid-push. On the laptop through the store API (ONE QUEUE: ci-runner's); here the entry, its checker,
    its lease and its CI run, and its lander told."""
    who = Canceller(repo, claude_session_id(), bool(getattr(a, "owner", False)))
    if host_role() == "sync":
        return cancel_through_store(a.entry, st, who, getattr(a, "why", None))
    hits = [e for e in ChangeRecords(st, d).open() if a.entry in e["id"]]
    if len(hits) == 1:
        e = hits[0]
        return _refused_or(e["id"], cancel_refusal(who, e["id"], e["status"], e), lambda by: cancel_entry(st, d, e, by))
    return cancel_stranded(a.entry, repo, st, who)


def _refused_or(eid: str, verdict: tuple[str, str], cancel: Callable[[str], object]) -> int:
    """`cancel(authority)` when the cancel is allowed (and said), else the refusal said: exit 1."""
    by, why_not = verdict
    if why_not:
        print(f"not cancelled: {why_not}")
        return 1
    cancel(by)
    print(f"cancelled {eid}")
    return 0


def _cancel_single_open_change(entry: str, st: Any, who: Canceller, cancel: Callable[[str, str], object]) -> int:
    """The one open change whose id holds `entry`, `cancel(its id, authority)` when allowed; else the miss or refusal said: exit 1."""
    ids = [r["id"] for r in change_rows(st) if entry in r["id"]]
    if len(ids) != 1:
        print(f"no single open change matches {entry!r}: `agentctl land status`")
        return 1
    eid = ids[0]
    item = st.item("change", eid) or {}
    return _refused_or(eid, cancel_refusal(who, eid, item.get("state") or "", item.get("data") or {}),
                       lambda by: cancel(eid, by))


def cancel_through_store(entry: str, st: Any, who: Canceller, why: str | None = None) -> int:
    return _cancel_single_open_change(entry, st, who, lambda eid, by: st.cancel_change(eid, why=why, by=by))


def cancel_stranded(entry: str, repo: str, st: Any, who: Canceller) -> int:
    """An open change item no entry of this checkout carries (stranded), cancelled through its item alone."""
    return _cancel_single_open_change(entry, st, who, lambda eid, by: cancel_submitted(st, eid, repo=repo, by=by))
