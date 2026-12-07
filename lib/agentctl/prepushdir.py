# agentctl, part `prepushdir`: where the pre-push hook builds its checkout, and which of its leftovers are dead (the decisions)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Callable, NamedTuple, Optional, Sequence


# Every landing builds a full checkout under <base>/agentctl-prepush.XXXXXX/tree and removes it after its run. The
# laptop's file events swamp fseventsd (CPU 137-184%, 19 GB, fs_usage 2026-12-06), so the churn goes to the owner's
# APFS volume with FSEvents logging off (`.fseventsd/no_log`), the temp directory when it is not there.
PREPUSH_VOLUME = "/Volumes/kinowo-cache"
PREPUSH_SUBDIR = "agentctl-prepush"
TREE_PREFIX = "agentctl-prepush."
OWNER_FILE = "owner.pid"  # the hook's own pid, written at mktemp: a tree is dead when its owner is
NO_OWNER_MAX_AGE = 8 * 3600  # a tree of a hook with no owner file (before it existed): as long as testtmp holds a temp dir


class PrepushTree(NamedTuple):
    path: str
    owner: Optional[int]  # the hook's pid, None when it wrote none
    age: float  # s since the directory last changed


def prepush_base(configured: str, mounted: bool, writable: bool, tmp: str, volume: str = PREPUSH_VOLUME) -> str:
    """The directory the trees go under: the configured one, else the volume's when it is mounted and writable, else tmp."""
    if configured:
        return configured
    return os.path.join(volume, PREPUSH_SUBDIR) if mounted and writable else tmp


def is_stale(tree: PrepushTree, alive: Callable[[int], bool]) -> bool:
    """Nobody owns the tree any more: its hook is dead, or (no owner file) it is old."""
    return tree.age > NO_OWNER_MAX_AGE if tree.owner is None or tree.owner <= 0 else not alive(tree.owner)


def stale_trees(trees: Sequence[PrepushTree], alive: Callable[[int], bool]) -> list[str]:
    """The paths of the trees nobody owns any more."""
    return [t.path for t in trees if is_stale(t, alive)]


def prepush_bases(configured: str, tmp: str) -> list[str]:
    """Where a hook's tree may be: the configured directory (else the volume's) and the temp directory."""
    return list(dict.fromkeys([configured or os.path.join(PREPUSH_VOLUME, PREPUSH_SUBDIR), tmp]))


def prunable_prepush_paths(porcelain: str) -> list[str]:
    """The `<base>/agentctl-prepush.X/tree` checkouts that `git worktree list --porcelain` marks prunable."""
    blocks = (b.splitlines() for b in porcelain.split("\n\n"))
    return [b[0][len("worktree "):] for b in blocks
            if b and b[0].startswith("worktree ") and any(x.startswith("prunable") for x in b)
            and os.path.basename(os.path.dirname(b[0][len("worktree "):])).startswith(TREE_PREFIX)]
