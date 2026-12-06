# agentctl, part `treeplace`: where agentctl's own long-lived lane trees go: the no-log volume, else beside the clone
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.knobread import env_text

# THE LANE TREES MOVED OFF THE FSEVENTS LOG (the owner, 2026-12-06): the sbt `target/` churn of ~20 worktrees under
# ~/projects/movies-* fed fseventsd. A lane worktree is now `<projects>/wt/<clone>-<name>`, `wt` a symlink to
# /Volumes/kinowo-cache/worktrees (FSEvents logging and Spotlight off), and agentctl's own tree `~/bin-wt/<name>`, a symlink
# to /Volumes/kinowo-cache/bin-wt. Only the trees agentctl creates for a long stay move here -- an owner's, a red
# fixer's, a blame probe's, a revert's (`tree_path`); its check, waiting, baseline and batch trees keep their sibling
# paths. THE FALLBACK is the old sibling `<clone>-<name>`, silently: a laptop with the volume absent or read-only, or a
# clone that is no `~/projects/<clone>` (the server's, a test's), works exactly as before -- a refusal would wedge
# every red's fixer on a detached disk, and the sibling costs only the churn the volume exists to avoid.
# GIT STORES REALPATHS: `git worktree list` says /Volumes/kinowo-cache/worktrees/movies-x while an agent stands in
# ~/projects/wt/movies-x. A path from one is compared with a path from the other only through `same_place`.
WT_VOLUME = "/Volumes/kinowo-cache"
LANE_DIR = "wt"
BIN_LINK = "bin-wt"


def knob_wt_volume() -> str:
    return env_text("AGENTCTL_WT_VOLUME", WT_VOLUME)  # the volume the lane trees go on (default /Volumes/kinowo-cache; a test's own directory)


def wt_links(projects: str, home: str, volume: str) -> list[tuple[str, str]]:
    """The two (link, target) pairs of the convention."""
    return [(os.path.join(projects, LANE_DIR), os.path.join(volume, "worktrees")),
            (os.path.join(home, BIN_LINK), os.path.join(volume, BIN_LINK))]


def lane_tree(clone: str, tail: str, projects: str, volume_usable: bool) -> str:
    """The path of tree `<clone>-<tail>`: under the `wt` link of `projects` when the clone sits directly in `projects`
    and the volume is usable, else the sibling `<clone>-<tail>`."""
    clone = os.path.normpath(clone)
    if volume_usable and os.path.dirname(clone) == os.path.normpath(projects):
        return os.path.join(projects, LANE_DIR, f"{os.path.basename(clone)}-{tail}")
    return f"{clone}-{tail}"


def link_missing(link: str) -> bool:
    return not os.path.lexists(link)


def ensure_wt_links(projects: str, home: str, volume: str) -> None:
    """Both symlinks and their target directories, made when missing (idempotent): a real directory or another link
    at either path is left alone -- it may hold live worktrees; `tree_path` then finds the link unusable."""
    for link, target in wt_links(projects, home, volume):
        os.makedirs(target, exist_ok=True)
        if link_missing(link):
            os.symlink(target, link)


def tree_path(clone: str, tail: str) -> str:
    """Where agentctl makes the tree `<clone>-<tail>`: `lane_tree` over the real volume and `~/projects`, as the REAL
    path (the one git lists), so a path recorded now equals the one `git worktree list` gives back."""
    home = os.path.expanduser("~")
    projects, volume = os.path.join(home, "projects"), knob_wt_volume()
    usable = os.path.isdir(volume) and os.access(volume, os.W_OK)
    if usable and os.path.dirname(os.path.normpath(clone)) == projects:
        ensure_wt_links(projects, home, volume)
        usable = os.path.isdir(os.path.join(projects, LANE_DIR)) and os.access(os.path.join(projects, LANE_DIR), os.W_OK)
    tree = lane_tree(clone, tail, projects, usable)
    return os.path.join(os.path.realpath(os.path.dirname(tree)), os.path.basename(tree))  # git records, and lists, the real path


def link_spellings(path: str, projects: str, home: str, volume: str) -> set[str]:
    """The spellings of a REAL path through the convention's links: `<volume>/worktrees/movies-x/y` is also
    `<projects>/wt/movies-x/y`, `<volume>/bin-wt/n` also `<home>/bin-wt/n` -- how an agent that stands in a link names
    a tree git lists by its real path (a transcript's tool calls, a process's cwd)."""
    return {link + path[len(target):] for link, target in wt_links(projects, home, volume)
            if path == target or path.startswith(target + os.sep)}


def same_place(a: str, b: str) -> bool:
    """Whether two paths name one place, either through a symlink (git lists a worktree by its real path)."""
    return os.path.realpath(a) == os.path.realpath(b)
