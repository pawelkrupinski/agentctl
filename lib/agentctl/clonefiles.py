# agentctl, part `clonefiles`: THE LEAF the server clone's healing touches the disk through: its place, its broken copies, its worktrees' admin directories
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files): cloneheal decides what to do, this module touches the disk.

import glob
import os
import shutil
from dataclasses import dataclass
from agentctl.clones import clone_side
from agentctl.ids import stamp
from agentctl.statefile import unlink_file


@dataclass(frozen=True)
class WorktreeAdmin:
    """What a broken clone's worktree admin directory said: where its tree's `.git` file is, what its HEAD held, and
    whether that file is still there (a tree that is gone is nothing to link)."""
    gitfile: str
    head: str
    linked: bool


def has_git_dir(repo: str) -> bool:
    """Whether repo holds a `.git` directory."""
    return os.path.isdir(os.path.join(repo, ".git"))


def make_room(repo: str, aside: str) -> None:
    """Free the place repo for a clone: an empty directory is removed, anything else there is moved to `aside` (kept, never overwritten)."""
    if os.path.isdir(repo) and not os.listdir(repo):
        os.rmdir(repo)
    elif os.path.lexists(repo):
        os.rename(repo, aside)


def move_path(source: str, target: str) -> None:
    os.rename(source, target)


def remove_tree(path: str) -> None:
    """Remove the directory tree at path, whatever cannot be removed left."""
    shutil.rmtree(path, ignore_errors=True)


def broken_path(repo: str, now: float) -> str:
    """Where a broken copy of repo is kept: `<repo>.broken-<stamp of now>`."""
    return f"{repo}.broken-{stamp('entry', now)}"


def broken_copies(repo: str) -> list[str]:
    """The paths of every `<repo>.broken-*` beside repo."""
    return glob.glob(f"{glob.escape(os.path.abspath(repo))}.broken-*")


def worktree_admins(broken: str) -> list[tuple[str, str]]:
    """(admin directory, name) of each worktree the broken clone knew, by name."""
    root = os.path.join(broken, ".git", "worktrees")
    names = sorted(os.listdir(root)) if os.path.isdir(root) else []
    return [(os.path.join(root, name), name) for name in names]


def read_worktree_admin(old: str) -> WorktreeAdmin | None:
    """The worktree admin directory `old` as read; None when its gitdir or HEAD file does not read."""
    try:
        with open(os.path.join(old, "gitdir")) as f:
            gitfile = f.read().strip()
        with open(os.path.join(old, "HEAD")) as f:
            head = f.read().strip()
    except OSError:
        return None
    return WorktreeAdmin(gitfile, head, os.path.isfile(gitfile))


def write_worktree_admin(new: str, gitfile: str, head_line: str) -> None:
    """Make the worktree admin directory `new` (gitdir, commondir, HEAD) and point the tree's `.git` file at it."""
    os.makedirs(new, exist_ok=True)
    for name, text in (("gitdir", gitfile + "\n"), ("commondir", "../..\n"), ("HEAD", head_line + "\n")):
        with open(os.path.join(new, name), "w") as f:
            f.write(text)
    with open(gitfile, "w") as f:
        f.write(f"gitdir: {new}\n")


def clear_suspect(repo: str) -> None:
    """Remove the suspect mark beside repo."""
    unlink_file(clone_side(repo, "suspect.json"))
