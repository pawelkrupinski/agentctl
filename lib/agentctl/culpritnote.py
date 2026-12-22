# agentctl, part `culpritnote`: the notes on a red's culprit: what a fixer is briefed with and what the status shows
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import remote
from agentctl.paths import tilde
from agentctl.lander import blame_change_name, lander_name
from agentctl.culpritrevert import blame_culprit


def _refuted_note(g: Any, shas: Any, b: Any) -> Any:
    """The fixer's note when the revert of the blamed change did not clear the red."""
    return (f" THE BLAME WAS WRONG: {blame_change_name(g)} ({shas}) was reverted and that did not clear this red, so "
            f"it is being relanded ({(b.get('reland') or {}).get('msg') or 'due'}). Look elsewhere for the cause.")


def _offending_note(g: Any, shas: Any, b: Any, rv: Any) -> Any:
    """The fixer's note naming the offending change: reverted (rv ok) or not."""
    offending = (f" THE OFFENDING CHANGE is {blame_change_name(g)} ({shas}: `git show {shas}`), landed from "
                 f"{tilde(str(g.get('worktree') or '?'))}; its parent passes the same check, its end fails")
    if rv.get("ok"):
        return (f"{offending} ({str(b.get('evidence') or '')[:200]}). It was REVERTED ({rv.get('msg')}): your job is to "
                f"make it land again, fixed -- in your worktree, after `git fetch {remote()} && git rebase "
                f"{remote()}/main`, `git revert <the revert's sha>` re-applies it; add the fix and land it "
                f"(`Fixes-Red:` not needed: the revert fixed the red). Its lander could not be revived: "
                f"{b.get('revive_failed') or 'none recorded'}.")
    return (f"{offending}. Its revert could not be landed ({rv.get('msg') or 'not tried'}): fix it forward "
            f"(`Fixes-Red:`).")


def blame_note(b: dict[str, Any] | None) -> str:
    """What a fresh fixer is told of a red's blame (its change's diff and worktree), or ''."""
    b = b or {}
    g = blame_culprit(b)
    if not g:
        return ""
    shas = " ".join(c[:10] for c in g["commits"])
    if b.get("state") == "refuted":
        return _refuted_note(g, shas, b)
    return _offending_note(g, shas, b, b.get("revert") or {})


def _lander_text(g: Any) -> Any:
    """Who landed the blamed change: its lander's name, or the owner by hand when no session did."""
    return lander_name(g.get("lander")) if (g.get("lander") or {}).get("session") else "the owner (by hand)"


def blame_status(d: dict[str, Any]) -> tuple[str, str] | None:
    """The red's blame for the status line and `red status`: (text, short) or None."""
    b = d.get("blame") or {}
    g = blame_culprit(b)
    if not g:
        return None
    rv = b.get("revert") or {}
    who = _lander_text(g)
    name, short = blame_change_name(g), g.get("change") or g["commits"][0][:9]
    if b.get("state") == "refuted":
        return f"blame refuted: the revert of {name} did not clear it; relanded", f"revert of {short} refuted"
    if rv.get("ok"):
        rev = "; lander revived" if b.get("revived") else ""
        return f"REVERTED {name} ({rv.get('msg')}), landed by {who}{rev}", f"reverted {short}{rev}"
    if rv:
        return f"revert of {name} failed: {rv.get('msg')}", "revert failed"
    return f"culprit: {name}, landed by {who}", f"culprit {short}"
