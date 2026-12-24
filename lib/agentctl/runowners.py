# agentctl, part `runowners`: who owns a branch run (matched after the fact when nobody recorded it), and why an owner-less branch red is an orphan
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from typing import Any
from agentctl.core import dir_exists, git
from agentctl.procs import record_alive
from agentctl.waitingdir import waiting_dir
from agentctl.onmain import Landed, MainContainment
from agentctl.worktrees import CACHE_TREES, internal_trees_dir, worktrees
from agentctl.paths import tilde
from agentctl.ports import ItemStore, Run
from agentctl.dispatchrecords import (
    dispatch_by_key, dispatch_for, dispatch_key, dispatch_stamp, replace_dispatch, save_dispatch, unmatched_lately)
from agentctl.caches import MainLooks


MEASURE_BRANCH = re.compile(r"^measure/[^/]+/([0-9a-f]{7,40})-[0-9A-Za-z]+$")


OWNER_REMATCH = 3600  # an unmatched branch is matched again after this long


INTERNAL_TREE = re.compile(r"-wt-(check-\d+|waiting|batch)$")  # legacy fallback: trees made before they were tagged


def internal_tree(path: str | None) -> bool:
    """agentctl's own trees -- tagged at creation (mark_internal): the queue's check trees, the baseline / recheck /
    `waiting` / batch trees, a finished red fixer's tree, the queue's work clone, tool caches -- never an owner, author
    or fixer (2026-10-27: the status line said `main #2146 → check-1 committed` for a fix that had landed; ci-why
    credited movies-wt-baseline-65721). A queued change's owner is its queue entry's source worktree."""
    import hashlib
    p = os.path.realpath(path or "")
    tagged = os.path.exists(internal_trees_dir(hashlib.sha1(p.encode()).hexdigest() + ".json"))
    return internal_path(p, tagged, os.path.realpath(CACHE_TREES), os.path.realpath(waiting_dir()))


def internal_path(p: str, tagged: bool, cache_root: str, waiting_root: str) -> bool:
    """Whether the real path p is an internal tree: tagged at creation, a legacy-named one, or under the tool caches' or the waiting root."""
    return (tagged or bool(INTERNAL_TREE.search(p.rstrip("/"))) or p.startswith(cache_root.rstrip("/") + "/")
            or p.startswith(waiting_root.rstrip("/") + "/"))


def agent_worktrees(repo: str) -> list[dict[str, Any]] | None:
    """repo's existing worktrees but agentctl's internal ones; None when git cannot list them."""
    try:
        return [w for w in worktrees(repo) if isinstance(w.get("worktree"), str) and os.path.isdir(w["worktree"])
                and not internal_tree(w["worktree"])]
    except (RuntimeError, OSError):
        return None


def worktree_holding(repo: str, sha: str) -> str | None:
    """The worktree whose HEAD is sha, else the one whose HEAD reflog holds it (the agent's own commit, since rebased).
    Never one of agentctl's internal trees."""
    trees = agent_worktrees(repo)
    if trees is None:
        return None
    trees = trees[1:] + trees[:1]  # an agent's worktree before the root checkout (often on main itself)
    for w in trees:
        if str(w.get("HEAD", "")).startswith(sha):
            return w["worktree"]
    for w in trees:
        r = git(w["worktree"], "reflog", "--format=%H", "HEAD", check=False)
        if r.returncode == 0 and any(h.startswith(sha) for h in r.stdout.split()):
            return w["worktree"]
    return None


def queue_entry_worktree(store: ItemStore | None, entry_id: str) -> str | None:
    """The worktree change entry_id was submitted from (its change item's), or None (no such change; no store: a
    snapshot read without one)."""
    it = store.item("change", entry_id) if store is not None and entry_id else None
    worktree: str | None = ((it or {}).get("data") or {}).get("worktree")
    return worktree


def branch_base(branch: str | None, run: Run) -> str | None:
    """The commit a branch run was built on: a measure/<user>/<sha>-<x> branch names it (identity-ci-run pushes main's CI
    laid over it), else the run's head commit."""
    m = MEASURE_BRANCH.match(branch or "")
    return m.group(1) if m else run.get("headSha")


def rematch_gone_owner(repo: str | None, branch: str, run: Run, rec: dict[str, Any], *, looks: MainLooks) -> dict[str, Any] | None:
    """The record of a worktree that took over a branch run whose owner `rec` is gone (its worktree removed / pid dead):
    a live worktree holding its commit, recorded in place of the dead one; None when nobody holds it."""
    rid = run.get("databaseId")
    base = branch_base(branch, run)
    wt = repo and base and commit_on_main(repo, base, looks=looks) is Landed.NOT_LANDED and worktree_holding(repo, base)  # main's are everywhere
    if not wt:
        return None
    # another worktree, or the same one outliving its agent's process: the worktree owns it now
    new = {"branch": branch, "run_id": rid, "workflow": run.get("workflowName"), "worktree": wt, "sha": base,
           "purpose": f"re-matched: its owner {owner_text(rec)} is gone", "source": "matched", **dispatch_stamp(looks.clock())}
    replace_dispatch(branch, rid, new)
    return new


def is_check_branch(branch: str) -> bool:
    """A queue check's branch (`check/...`)."""
    return branch.startswith("check/")


def holder_of_branch(repo: str | None, store: ItemStore | None, branch: str, base: str | None) -> tuple[str | None, str | None]:
    """(worktree, how) that holds a branch run nobody recorded: a check/ branch's queue entry, else the worktree holding
    its commit; (None, None) when nobody does."""
    wt, how = None, None
    if is_check_branch(branch):
        # the lane and mode prefixes off (remote_check: check/red-<...>; remote_mode_prefix: check/fast-<id>,
        # check/verify-<sha>-<id>): the entry's own id
        wt, how = (queue_entry_worktree(store, re.sub(r"^(red-)?(fast-|verify(areas)?-[0-9a-f]{40}-)?", "", branch[len("check/"):])),
                   "its queue entry")
    if not wt and repo and base:
        wt, how = worktree_holding(repo, base), f"the worktree that holds {base[:9]}"
    return wt, how


def match_unrecorded(repo: str | None, store: ItemStore | None, branch: str, run: Run, now: float) -> dict[str, Any] | None:
    """The owner record of a branch run nobody recorded: matched after the fact and recorded, else an `unmatched` mark
    (None; not tried again for OWNER_REMATCH)."""
    rid = run.get("databaseId")
    key = dispatch_key(branch)
    old = dispatch_by_key(key)
    if unmatched_lately(old, OWNER_REMATCH, now):
        return None
    base = branch_base(branch, run)
    wt, how = holder_of_branch(repo, store, branch, base)
    if not wt:
        save_dispatch({"branch": branch, "run_id": rid, "workflow": run.get("workflowName"), "source": "unmatched",
                       **dispatch_stamp(now)}, key)
        return None
    return save_dispatch({"branch": branch, "run_id": rid, "workflow": run.get("workflowName"), "worktree": wt,
                          "sha": base, "purpose": f"matched by branch name ({how})", "source": "matched",
                          **dispatch_stamp(now)}, key)


def owner_of(repo: str | None, store: ItemStore | None, branch: str, run: Run, *, looks: MainLooks) -> dict[str, Any] | None:
    """The owner record of a branch run, matched after the fact (and recorded) when nobody recorded one."""
    rec = dispatch_for(branch, run.get("databaseId"))
    if rec and owner_gone(rec):  # its worktree removed / pid dead: a live worktree holding its commit takes it over
        return rematch_gone_owner(repo, branch, run, rec, looks=looks) or rec  # nobody holds it: orphan_why closes it, naming the gone owner
    return rec or match_unrecorded(repo, store, branch, run, looks.clock())


def owner_gone(rec: dict[str, Any] | None):
    """True when the owner is gone: its worktree removed, or its recorded pid dead. None: no owner known."""
    if not rec or not (rec.get("worktree") or rec.get("pid")):
        return None
    if rec.get("worktree") and not os.path.isdir(rec["worktree"]):
        return True
    if rec.get("pid") and not record_alive(rec):
        return True
    return False


def commit_on_main(repo: str | None, base: str | None, *, looks: MainLooks) -> Landed:
    """LANDED/NOT_LANDED: base's work is on main (MainContainment.landed: ancestor or patch-equivalent, main fetched when the
    clone does not hold it); UNKNOWN: unknown here (no repo or no base, no main ref, git unable to compare)."""
    return MainContainment(repo, looks=looks).landed(base) if repo and base else Landed.UNKNOWN


def owner_gone_why(rec: dict[str, Any] | None) -> str:
    return "its worktree removed" if worktree_removed(rec) else "its process ended"


def worktree_removed(rec: dict[str, Any] | None) -> bool:
    """The owner record names a worktree that no longer exists."""
    worktree = (rec or {}).get("worktree")
    return bool(worktree) and not dir_exists(worktree)


def orphan_why(repo: str | None, rec: dict[str, Any] | None, base: str | None, main_runs_it: bool = True,
               main_since: int | str | None = None, *, looks: MainLooks) -> str | None:
    """Why a branch red is an ORPHAN, else None: no LIVE owner (no record, or its worktree removed / pid dead -- 2026-11-02:
    eight reds sat on the status line naming worktrees removed days before) and no worktree holding its commit, AND nothing on main
    to compare it with -- its commit is not on main, or it is but main runs no such workflow (it can never PREDICT MAIN
    RED). A commit on main whose workflow main runs keeps today's behaviour; an unknown answer is never an orphan."""
    gone = owner_gone(rec)
    if rec and not gone:  # a live owner (or one we can't judge: no worktree or pid recorded) keeps it
        return None
    on = commit_on_main(repo, base, looks=looks)
    if on is Landed.UNKNOWN:
        return None
    sha = str(base)[:9]
    who = (f"its owner {owner_text(rec, short=True)} is gone ({owner_gone_why(rec)})" if gone else "no owner record") \
        + f", no worktree holds its commit {sha}"
    return _orphan_reason(who, on, main_runs_it, main_since)


def _orphan_reason(who: str, on: Landed, main_runs_it: bool, main_since: int | str | None) -> str | None:
    """The words saying why a red with no live owner is an orphan, given where its commit stands; None: it is not one."""
    if on is Landed.NOT_LANDED:
        return f"{who}, and it is not on main"
    if not main_runs_it:
        return f"{who}, and main runs no such workflow"
    if main_since:  # main's own run of the workflow came after it, on a commit holding this one: it predicts nothing
        return f"{who}, and main's own run #{main_since} came since"
    return None


def owner_text(rec: dict[str, Any] | None, short: bool = False) -> str:
    if not rec:
        return "NOBODY (no owner record, no worktree holds its commit)"
    wt = rec.get("worktree") or ""
    who = rec.get("agent") or (f"session {rec['session'][:8]}" if rec.get("session") else None)
    if not wt:
        return who or "?"
    if short:
        return os.path.basename(wt)
    return tilde(wt) + (f" ({who})" if who and who != os.path.basename(wt) else "")


