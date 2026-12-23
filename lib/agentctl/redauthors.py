# agentctl, part `redauthors`: a red's authors: the commits it holds, who landed them, whether their sessions are still at work
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.clock import wall_epoch
from agentctl.core import print_error, git
from agentctl.allowedpaths import allowed_path
from agentctl.runowners import worktree_holding
from agentctl.gitrepo import commit_known
from agentctl.authorliveness import author_liveness
from agentctl.ports import ItemStore, RedUnit
from agentctl.itemfind import find_items
from agentctl.lander import LANDER_KEEP


def _green_older_than(runs: Any, rid: Any) -> Any:
    """The first completed green run of runs, with a head commit, whose id is below rid, or None."""
    return next((r for r in runs if r.get("status") == "completed" and r.get("conclusion") == "success"
                 and (r.get("databaseId") or 0) < rid and r.get("headSha")), None)


def _green_before(repo: Any, u: Any) -> Any:
    """The head sha of the first completed green run of u's workflow older than u's run, when the clone has its commit."""
    green = _green_older_than(u.get("runs") or [], u["run"].get("databaseId") or 0)
    return green["headSha"] if green and commit_known(repo, green['headSha']) else None


def red_commits(repo: str | None, u: RedUnit, limit: int = 30) -> list[str]:
    """The commits of the red run since the workflow's last green run on main (newest first); just its head when the
    range cannot be read here."""
    red = u["run"].get("headSha")
    if not repo or not red or not commit_known(repo, red):
        return [red] if red else []
    green = _green_before(repo, u)
    if green:
        r = git(repo, "rev-list", f"--max-count={limit}", red, f"^{green}", check=False)
    else:
        r = git(repo, "rev-list", "--max-count=1", red, check=False)
    return [s for s in r.stdout.split() if s] if r.returncode == 0 else [red]


def landed_heads(store: Any) -> dict[str, dict[str, Any]]:
    """{pushed head sha: {worktree, session}}: the changes that landed, as their change items recorded them at
    submission (audit #15: the author comes from the change item, never from an inherited environment)."""
    out = {}
    try:
        for it in find_items(store, "change", ["landed"], since=store.clock() - LANDER_KEEP,
                              data_keys=("landed_sha", "worktree", "session")):  # blame reads landings that recent
            data = it.get("data") or {}
            if data.get("landed_sha"):
                out[data["landed_sha"]] = {"worktree": data.get("worktree"), "session": data.get("session")}
    except (Exception, SystemExit) as e:
        print_error(f"red authors: the change items could not be read ({str(e)[:160]}); no authors named")
    return out


def _landed_head(heads: Any, c: Any) -> Any:
    """The landed head (by exact or abbreviated sha) of commit c, or None."""
    return heads.get(c) or next((v for k, v in heads.items() if c.startswith(k) or k.startswith(c)), None)


def _commit_owners(repo: Any, store: Any, commits: Any) -> Any:
    """{commit: the landed head (or the holding worktree) that owns it}: a change's commits (oldest first) end at its
    landed head; the ones not landed belong to the worktree holding them."""
    heads = landed_heads(store)
    owner: dict[Any, Any] = {}
    pending: list[Any] = []
    for c in reversed(commits):  # oldest first: a change's commits end at its landed head
        pending.append(c)
        h = _landed_head(heads, c)
        if h:
            for p in pending:
                owner[p] = h
            pending = []
    for c in pending:
        wt = worktree_holding(repo, c)
        if wt:
            owner[c] = {"worktree": wt}
    return owner


def _by_worktree(commits: Any, owner: Any) -> Any:
    """{real worktree path: {worktree, shas (newest first), pids, session}} of the commits whose owner's worktree is an
    allowed, existing directory."""
    by_wt: dict[Any, Any] = {}
    for c in commits:  # newest first
        h = owner.get(c)
        if not h or not h.get("worktree") or not allowed_path(h["worktree"]) or not os.path.isdir(h["worktree"]):
            continue
        a = by_wt.setdefault(os.path.realpath(h["worktree"]), {"worktree": h["worktree"], "shas": [], "pids": set(),
                                                               "session": h.get("session")})
        a["shas"].append(c)
    return by_wt


def red_authors(repo: str | None, store: ItemStore, u: RedUnit, now_: float | None = None) -> list[dict[str, Any]]:
    """[{worktree, session, shas, pids, live, activity}] for the commits of the red run, the newest commit's author
    first. Live: an agent process works in that worktree now and it was active lately."""
    t = now_ if now_ is not None else wall_epoch()  # against git times and mtimes
    commits = red_commits(repo, u)
    if not repo or not commits:
        return []
    return author_liveness(repo, _by_worktree(commits, _commit_owners(repo, store, commits)), t)
