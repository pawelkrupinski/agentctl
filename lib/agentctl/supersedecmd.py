# agentctl, part `supersedecmd`: agentctl supersede: marking a worktree superseded by a successor, and listing the marks
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
from typing import Any
from agentctl.statefile import write_json
from agentctl.timefmt import iso_at
from agentctl.core import git, remote
from agentctl.paths import tilde
from agentctl.onmain import landed_state
from agentctl.superseded import superseded_marks, superseded_path
from agentctl.ports import ItemStore
from agentctl.itemfind import find_items


def _successor_worktree(path: Any, by: Any) -> Any:
    top = git(path, "rev-parse", "--show-toplevel", check=False).stdout.strip()
    if not top:
        raise ValueError(f"{by} is no git worktree")
    state = landed_state(top, f"refs/remotes/{remote()}/main", "HEAD")
    if state.unknown:
        raise ValueError(f"{os.path.basename(top)}: git cannot compare it with {remote()}/main, so what it carries is "
                         "unknown: fetch, then mark it superseded again")
    if not state.left:
        raise ValueError(f"{os.path.basename(top)} carries nothing that is not on main yet: mark it superseded once "
                         "its successor holds the work (commit it there first)")
    return os.path.basename(top), None, os.path.realpath(top), git(top, "rev-parse", "HEAD").strip()


def _successor_change(by: Any, store: Any) -> Any:
    found = find_items(store, "change", id_part=by)
    its = [i for i in found if i["id"] == by] or found
    if len(its) != 1:
        raise ValueError(f"--by {by}: no worktree of that name, and {'no' if not its else len(its)} change ids match it")
    it = its[0]
    wt = it["data"].get("worktree")
    return it["id"], it["id"], os.path.realpath(wt) if wt else None, it["data"].get("head")


def resolve_successor(by: str, repo: str, store: ItemStore):
    """(display name, change id or None, successor worktree or None, its head or None) of `--by`: a worktree path (or
    the name of a sibling of repo's worktrees), else a change id (the whole id or a unique part of it)."""
    cands = [os.path.expanduser(by), os.path.join(os.path.dirname(os.path.realpath(repo)), by)]
    path = next((c for c in cands if os.path.isdir(c)), None)
    if path:
        return _successor_worktree(path, by)
    return _successor_change(by, store)


def cmd_supersede(a: argparse.Namespace, store: Any) -> int:
    marks = superseded_marks()
    if not a.worktree:
        return _list_marks(marks, a.all)
    wt = os.path.realpath(os.path.expanduser(a.worktree))
    top = git(wt, "rev-parse", "--show-toplevel", check=False).stdout.strip() if os.path.isdir(wt) else ""
    if not top:
        print(f"supersede: {a.worktree} is no git worktree")
        return 2
    wt = os.path.realpath(top)
    if a.undo:
        m = marks.pop(wt, None)
        write_json(superseded_path(), marks)
        print(f"supersede: {tilde(wt)} " + ("is no longer marked" if m else "was not marked"))
        return 0
    if not a.by:
        print("usage: agentctl supersede <worktree> --by <worktree|change id>   (or --undo)")
        return 2
    return _mark_superseded(marks, wt, a.by, store)


def _list_marks(marks: Any, every: Any) -> Any:
    """Print the live marks (every: the closed and lapsed too)."""
    live = {w: m for w, m in marks.items() if every or m.get("state") in ("open", "landed")}
    for w, m in sorted(live.items()):
        print(f"{tilde(w)}: SUPERSEDED BY {m['by']} ({m.get('state')}{': ' + m['why'] if m.get('why') else ''})")
    if not live:
        print("supersede: no superseded worktree" + ("" if every else " open (--all: the closed and lapsed too)"))
    return 0


def _mark_superseded(marks: Any, wt: Any, by: Any, store: Any) -> Any:
    """Mark worktree wt superseded by `by` (a worktree or a change id): the mark written, or why it was refused (2)."""
    repo = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    repo = os.path.dirname(repo) if repo.endswith("/.git") else repo
    try:
        name, change, succ, head = resolve_successor(by, wt, store)
    except (Exception, SystemExit) as e:  # SystemExit: NoToken (a change id is read from the store)
        print(f"supersede: {str(e).replace('agentctl: ', '')}")
        return 2
    if succ and os.path.realpath(succ) == wt:
        print("supersede: a worktree cannot supersede itself")
        return 2
    now = store.clock()
    marks[wt] = {"by": name, "change": change, "worktree": succ, "head": head, "at": now, "marked": iso_at(now),
                 "state": "open", "repo": repo}
    write_json(superseded_path(), marks)
    print(f"SUPERSEDED BY {name}: {tilde(wt)} -- no orphan escalation; it closes itself once {name} lands")
    return 0
