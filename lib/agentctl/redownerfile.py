# agentctl, part `redownerfile`: an owner push filed: the commits ready on the worktree's branch, the red moved to fix-pending, the owner told the one-liner
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git, remote
from agentctl.paths import tilde
from agentctl.redrecord import red_what
from agentctl.red import red_move
from agentctl.fixerresume import unlanded_commits
from agentctl.ports import InboxSink


def owner_push_ahead(wt: str) -> tuple[Any, Any]:
    """(the commits of wt not on main, None), or (None, (rc, lines)) refusing: git cannot compare, or nothing to file."""
    git(wt, "fetch", "--quiet", remote(), "main", check=False)
    ahead = unlanded_commits(wt)
    if ahead is None:
        return None, (1, [f"NOT FILED: git cannot compare {tilde(wt)} with {remote()}/main: fetch, then file again"])
    if not ahead:
        return None, (1, [f"NOT FILED: nothing in {tilde(wt)} that is not on {remote()}/main"])
    return ahead, None


def owner_push_line(items: Any, o_r: Any, branch: Any, ahead: Any, wt: Any, note: Any, cmd: Any) -> Any:
    """The escalation line of an owner push: the reds, the commits ready on the branch, the owner's one-liner."""
    what = ", ".join(red_what(it["data"]) for it in items)
    return (f"RED OWNER PUSH: {what}: a fix is ready on {branch} ({len(ahead)} commit(s), "
            f"{', '.join(s[:10] for s, _ in ahead[:6])}) in {tilde(wt)}"
            + (f" -- {note}" if note else "") + f". {o_r} is owner-only (a push is a deploy): `! {cmd}`")


def file_owner_push(store: Any, o_r: Any, wt: str, items: Any, ahead: Any, note: Any, inbox: InboxSink) -> Any:
    """(rc, lines): each red to fix-pending with a fix of status `owner` (branch, head, the owner's one-liner), one escalation."""
    head = git(wt, "rev-parse", "HEAD").strip()
    branch = git(wt, "rev-parse", "--abbrev-ref", "HEAD", check=False).stdout.strip() or head[:10]
    tw = tilde(wt)
    cmd = f"git -C {tw} pull --rebase {remote()} main && git -C {tw} push {remote()} HEAD:main"
    t = store.clock()
    line = owner_push_line(items, o_r, branch, ahead, wt, note, cmd)
    for it in items:
        cur = store.item("red", it["id"])
        red_move(store, cur, "fix-pending", line, data={"fix": {"status": "owner", "entry": f"owner-push:{branch}",
                                                                "sha": head, "at": t, "worktree": wt, "cmd": cmd,
                                                                "note": note, "verify_since": t}})
    inbox.write("red", line, [line], [], 1, cwd=wt)
    return 0, [line, f"BLOCKED ON OWNER: {cmd}"]
