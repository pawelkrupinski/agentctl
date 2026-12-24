# agentctl, part `fixerresume`: a red's earlier fixer: its unlanded commits and the worktree a resume continues in
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.core import git, remote, dir_exists, path_exists
from agentctl.allowedpaths import allowed_path
from agentctl.fixerrecords import fixer_keys, fixer_records
from agentctl.redrepos import red_family
from agentctl.onmain import landed_state


def unlanded_commits(wt: Any) -> Any:
    """[(sha, author time)] of the worktree's commits not on origin/main (landed_state: a rebased copy on main counts as
    landed), oldest first; [] when it is not a worktree or nothing is left; None when git cannot compare (not "all
    landed": a caller leaves what it knows as it is)."""
    if not wt or not dir_exists(wt):
        return []
    state = landed_state(wt, f"refs/remotes/{remote()}/main", "HEAD")
    if state.unknown:
        return None
    out = []
    for sha in state.left:
        r = git(wt, "log", "-1", "--format=%at", sha, check=False)
        out.append((sha, int(r.stdout.strip() or 0) if r.returncode == 0 and r.stdout.strip().isdigit() else 0))
    return out


def fixers_of(key: str | None, run: tuple[str | None, str], fam: str | None = None) -> list[dict[str, Any]]:
    """The fixer records of a red: by its key (any run of it), by its run, or by its family (red-families.json)."""
    return [r for r in fixer_records() if key in fixer_keys(r) or (r.get("workflow"), str(r.get("run"))) == run
            or (fam and red_family(r) == fam)]


def _fixer_trees(u: Any) -> Any:
    """The worktrees a new fixer of red u might go on in, best first: the previous fixers' (newest started first), then
    the red's history and its prior work."""
    run = (u.get("workflow"), str((u.get("run") or {}).get("number")))
    trees = [r.get("worktree") for r in sorted(fixers_of(u.get("key"), run, red_family(u)),
                                                key=lambda r: str(r.get("started") or ""), reverse=True)]
    return trees + [h.get("worktree") for h in u.get("history") or []] + [(u.get("prior_work") or {}).get("worktree")]


def _continuable(wt: Any, found: Any) -> Any:
    """A worktree not yet found that is there, allowed and not stopped (RED-STOP.md)."""
    return bool(wt) and wt not in found and dir_exists(wt) and allowed_path(wt) and not path_exists(os.path.join(wt, "RED-STOP.md"))


def _continue_note(num: Any, wt: Any, found: Any) -> Any:
    """What a fixer going on in wt is told: read the unlanded commits, rebase, carry on, cherry-pick the others'."""
    note = (f"CONTINUE, NEVER START OVER: {wt} is the previous fixer's worktree of this red, with {len(found[wt])} "
            f"commit(s) not on {remote()}/main ({', '.join(s[:10] for s, _ in found[wt][:10])}). Read them first (`git log -p "
            f"{remote()}/main..HEAD`), `git fetch {remote()} && git rebase {remote()}/main` (never squash), carry the fix on from "
            f"there (add `Fixes-Red: {num}` to what you commit) and land each verified step with `~/bin/agentctl land`.")
    others = {w: c for w, c in found.items() if w != wt}
    if others:
        note += " Other earlier fixers of it left unlanded commits too: " + "; ".join(
            f"{w} ({', '.join(s[:10] for s, _ in c[:10])})" for w, c in others.items()) + \
            " -- cherry-pick what belongs to the fix (never squash), say why you leave the rest."
    return note


def previous_fixer_tree(u: Any) -> Any:
    """FIXER CONTINUITY (the owner, 2026-10-29: fixer -8 of #2473's red started fresh in movies-wt-red-2517 while -7's
    five commits sat unlanded in movies-wt-red-2473-5): a new fixer of the same red -- its key, any run of it -- goes on
    in the previous fixer's worktree when that holds commits not on origin/main (the most recently committed one),
    and is told to cherry-pick any other's. {worktree, note} or None. Read on the laptop at dispatch: the worktrees are
    here, never on ci-runner."""
    found = {}
    for wt in _fixer_trees(u):
        if _continuable(wt, found):
            left = unlanded_commits(wt)
            if left:  # None (git cannot compare): the tree is not offered as the one to continue in
                found[wt] = left
    if not found:
        return None
    wt = max(found, key=lambda w: max(at for _s, at in found[w]))
    return {"worktree": wt, "note": _continue_note((u.get("run") or {}).get("number"), wt, found)}
