# agentctl, part `blameworktree`: the worktree blame made for a revert that will never land: removed with its branch when only blame's reverts are in it, its queued changes cancelled
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.statemachines import machine_state, open_items
from agentctl.core import HOME, PROTECTED_BRANCHES, git, print_error, remote
from agentctl.procs import process_cwds
from agentctl.deletions import log_deletion
from agentctl.worktrees import worktrees
from agentctl.worktreeclose import own_ancestry
from agentctl.blamerefusal import REVERTS_CHANGE
from agentctl.waitingcancel import cancel_submitted
from agentctl.ports import ItemStore


def blame_only_reverts(repo: str, wt: str, change: str | None = None) -> list[str] | None:
    """The worktree's commits off <remote>/main, when every one is blame's own revert (`Reverts-Change:`, of `change`
    when given) -- else None: somebody else's work is in it, never removed."""
    main = f"{remote()}/main"
    r = git(wt, "rev-list", f"{main}..HEAD", check=False)
    if r.returncode != 0:
        return None
    shas = r.stdout.split()
    for c in shas:
        found = REVERTS_CHANGE.findall(git(wt, "log", "-1", "--format=%B", c, check=False).stdout)
        if not found or (change and change not in found):
            return None
    return shas


def _revert_worktree_blocker(repo: str, rw: str, change: str | None) -> str | None:
    """Why blame's revert worktree rw must stay (said after `kept: `), else None: it holds other commits, is in use, or is dirty."""
    if blame_only_reverts(repo, rw, change) is None:
        return "it holds commits that are not blame's revert"
    mine = own_ancestry()
    busy = [p for p, c in process_cwds().items() if p not in mine and (c == rw or c.startswith(rw + "/"))]
    if busy:
        return f"in use by pid {busy[:3]}"
    dirty = git(rw, "status", "--porcelain", "--untracked-files=no", check=False)
    return "uncommitted changes" if dirty.returncode or dirty.stdout.strip() else None


def _blame_drop_branch(root: str, branch: str, head: str, why: str) -> str:
    """' and branch X' once the revert's branch is deleted (unprotected, ref still at head), else ''."""
    if not branch or branch in PROTECTED_BRANCHES or \
            git(root, "update-ref", "-d", f"refs/heads/{branch}", head, check=False).returncode != 0:
        return ""
    log_deletion("branch", os.path.basename(root), branch, head, f"blame revert never landing: {why}")
    return f" and branch {branch}"


def blame_drop_revert_worktree(repo: str, wt: str | None, change: str | None, why: str, store: ItemStore) -> str:
    """Remove the worktree blame made for a revert that will never land, and its branch: only when its commits are all
    blame's reverts (blame_only_reverts), its tree clean and nobody in it; its open queue entries cancelled. Logged in
    agentctl-deleted.log. Returns one line saying what."""
    if not wt or not os.path.isdir(wt):
        return f"revert worktree {str(wt or '?').replace(HOME, '~')} already gone"
    rw = os.path.realpath(wt)
    kept = _revert_worktree_blocker(repo, rw, change)
    if kept:
        return f"revert worktree {rw.replace(HOME, '~')} kept: {kept}"
    cancelled = blame_cancel_changes_of(rw, why, store)
    branch = git(rw, "symbolic-ref", "-q", "--short", "HEAD", check=False).stdout.strip()
    head = git(rw, "rev-parse", "HEAD", check=False).stdout.strip()
    root = os.path.realpath(worktrees(rw)[0]["worktree"])
    r = git(root, "worktree", "remove", "--force", rw, check=False)
    if r.returncode:
        return f"revert worktree {rw.replace(HOME, '~')} kept: git worktree remove refused: {r.stderr.strip()[:160]}"
    log_deletion("worktree", os.path.basename(root), rw, head, f"blame revert never landing: {why}")
    msg = f"removed revert worktree {rw.replace(HOME, '~')}" + _blame_drop_branch(root, branch, head, why)
    return msg + (f"; cancelled {', '.join(cancelled)}" if cancelled else "")


def _cancelled(st: ItemStore, cid: str, why: str) -> bool:
    """Cancel queued change cid; False (logged) when that failed."""
    try:
        cancel_change = getattr(st, "cancel_change", None)  # the remote store cancels itself; a local one goes through cancel_submitted
        if cancel_change:
            cancel_change(cid, why=why)
        else:
            cancel_submitted(st, cid, why=why)
        return True
    except (Exception, SystemExit) as e:
        print_error(f"could not cancel {cid} ({why}): {str(e)[:120]}")
        return False


def blame_cancel_changes_of(wt: str, why: str, st: ItemStore) -> list[str]:
    """Cancel every open queued change submitted from `wt`; returns their ids."""
    rw = os.path.realpath(wt)
    out: list[str] = []
    try:
        items = open_items(st, "change")
    except (Exception, SystemExit):
        return out
    for it in items:
        if machine_state("change", it["state"]).terminal or \
                os.path.realpath(str((it.get("data") or {}).get("worktree") or "")) != rw:
            continue
        if _cancelled(st, it["id"], why):
            out.append(it["id"])
    return out
