# agentctl, part `worktrees`: agent worktrees: whose one is (claimant, worktree_of), the trees agentctl made for itself, the clone's shared exclude file.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Optional
from agentctl.statefile import note_failure, read_text_or, write_json

from agentctl.storeknobs import knob_internal_trees_dir
from agentctl.core import HOME, PROTECTED_BRANCHES, dir_exists, git, remote
from agentctl.allowedpaths import allowed_path
from agentctl.procs import safe_cwd
from agentctl.paths import claude_session_id, state_root
from agentctl.fixerrecords import agent_name
from agentctl.onmain import landed_state


def internal_trees_dir(*parts: str) -> str:
    d = knob_internal_trees_dir() or state_root("internal-trees")
    return os.path.join(d, *parts)


def mark_internal(path: str) -> Any:
    """Tag a worktree agentctl made for itself (check-N, baseline, recheck, waiting, batch, a finished red fixer's):
    a registry entry, so owner and fixer detection exclude it by the tag, not by what the tree is called."""
    if not path:
        return path
    register_internal(path)
    return path


def register_internal(path: str) -> None:
    """Write the registry entry of internal worktree `path`; a failure is noted, never raised."""
    try:
        import hashlib
        p = os.path.realpath(path)
        os.makedirs(internal_trees_dir(), exist_ok=True)
        write_json(internal_trees_dir(hashlib.sha1(p.encode()).hexdigest() + ".json"), {"path": p})
    except OSError as e:
        note_failure("worktree registry not written", e)


def claimant(cwd: str | None = None) -> str:
    """The agent name (agent_name: a dispatched fixer's, by its session's record), else the Claude session, else the
    worktree."""
    return named_claimant(agent_name(), claude_session_id()) or worktree_label(cwd)


def worktree_label(cwd: str | None) -> str:
    """The name of the worktree holding cwd (this process's own directory when none is given), else of that directory."""
    here = cwd or safe_cwd()
    top = worktree_of(here)
    return os.path.basename(top or here)


def named_claimant(name: str | None, session_id: str | None) -> str | None:
    """The agent's name, else `session <first 8 of its id>`, else None."""
    if name:
        return name
    return f"session {session_id[:8]}" if session_id else None


def worktree_of(path: str | None) -> str | None:
    return toplevel_of_dir(path) if path else None


def toplevel_of_dir(path: str) -> str | None:
    """The top level of the worktree holding directory `path`, None when it is no directory or no worktree."""
    if not dir_exists(path):
        return None
    r = git(path, "rev-parse", "--show-toplevel", check=False)
    return r.stdout.strip() if r.returncode == 0 else None


def worktree_exclude(wt: str, names: Any) -> None:
    """Keep agentctl's notes in worktree wt out of every commit and `git status`: each name in the clone's shared
    info/exclude (once). Raises OSError."""
    common = git(wt, "rev-parse", "--git-common-dir", check=False).stdout.strip()
    excl = os.path.join(wt if not os.path.isabs(common) else "", common, "info", "exclude")
    os.makedirs(os.path.dirname(excl), exist_ok=True)
    have = read_text_or(excl, "")
    add = excludes_to_add(have, names)
    if add:
        with open(excl, "a") as f:
            f.write("\n".join(add) + "\n")


def excludes_to_add(have: str, names: list[str]) -> list[str]:
    """The names the exclude file's text `have` does not list yet."""
    return [p for p in names if p not in have.split()]


def worktrees(repo: str) -> list[dict[str, Any]]:
    return [w for w in listed_worktrees(git(repo, "worktree", "list", "--porcelain")) if allowed_worktree(w)]


def deletable_branch(branch: str | None, checked_out: set[Any]) -> bool:
    """Whether the closed worktree's `branch` may be deleted: it is named, no protected one, and no other worktree has
    it out (`checked_out`: the full refs the worktrees hold)."""
    return bool(branch) and branch not in PROTECTED_BRANCHES and f"refs/heads/{branch}" not in checked_out


def listed_worktrees(porcelain: str) -> list[dict[str, Any]]:
    """`git worktree list --porcelain`'s blocks as {key: value} (a key without a value: True), in order."""
    wts: list[dict[str, Any]] = []
    cur: dict[str, Any] = {}
    for line in porcelain.splitlines() + [""]:
        if not line:
            if cur:
                wts.append(cur)
            cur = {}
            continue
        k, _, v = line.partition(" ")
        cur[k] = v if v else True
    return wts


def allowed_worktree(w: dict[str, Any]) -> bool:
    """Whether a listed worktree is one agentctl may touch (allowed_path); one with no path is kept."""
    return not isinstance(w.get("worktree"), str) or allowed_path(w["worktree"])


def gitdir_activity(repo: str, wt_path: str) -> Optional[float]:
    gd = git(repo, "-C", wt_path, "rev-parse", "--absolute-git-dir", check=False)
    if gd.returncode != 0:
        return None
    d = gd.stdout.strip()
    mt = [os.stat(os.path.join(d, f)).st_mtime for f in ("HEAD", "index", "logs/HEAD", "ORIG_HEAD") if os.path.exists(os.path.join(d, f))]
    return max(mt) if mt else None


def merged_reason(repo: str, head: str, main: str) -> Optional[str]:
    state = landed_state(repo, main, head)
    return merge_proof(state.how, len(state.commits), remote())


def merge_proof(how: str | None, commits: int, remote_name: str) -> Optional[str]:
    """What proves a head merged -- how the landing state says it landed -- or None: not landed, or unknown (git cannot
    compare), no proof of a merge."""
    if how == "ancestor":
        return f"ancestor of {remote_name}/main"
    if how == "patch-equivalent":
        return f"all {commits} commit(s) patch-equivalent on {remote_name}/main (by patch-id or changed lines)"
    return None


CACHE_TREES = os.path.join(HOME, ".cache") + "/"  # tool-owned trees (e.g. kinowo-identity measure-local): reused, not litter


