# agentctl, part `prepushsweep`: the pre-push directories on disk: the volume's facts, the dead trees listed and removed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import shutil
from typing import Callable, Optional, Sequence
from agentctl.clock import wall_epoch
from agentctl.govknobs import knob_prepush_dir
from agentctl.prepushdir import OWNER_FILE, PREPUSH_VOLUME, TREE_PREFIX, PrepushTree, prepush_bases, prunable_prepush_paths, stale_trees
from agentctl.procrunner import ProcessRunner
from agentctl.selfcode import TOOL_PATH


def volume_facts(volume: str = PREPUSH_VOLUME) -> tuple[bool, bool]:
    """(the volume is a mount point, the user can write it)."""
    return os.path.ismount(volume), os.access(volume, os.W_OK)


def _tree_of(path: str, now: float) -> Optional[PrepushTree]:
    """The pre-push dir at `path` (None when it is no directory): its owner file's pid (None when it has none) and its age."""
    try:
        age = now - os.lstat(path).st_mtime
    except OSError:
        return None
    try:
        with open(os.path.join(path, OWNER_FILE)) as f:
            owner: Optional[int] = int(f.read().strip())
    except (OSError, ValueError):  # no owner file (a hook from before it existed), or a torn one
        owner = None
    return PrepushTree(path, owner, age) if os.path.isdir(path) else None


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # a live process of another user
        return True
    return True


def drop_tree(path: str, repo: str, runner: ProcessRunner) -> None:
    """A pre-push dir removed: its checkout unregistered from `repo` (`git worktree remove`), the directory gone."""
    runner.run(["git", "-C", repo, "worktree", "remove", "--force", os.path.join(path, "tree")], capture_output=True, text=True)
    shutil.rmtree(path, ignore_errors=True)


def missing_prepush_trees(runner: ProcessRunner, repo: str) -> list[str]:
    """The checkouts `repo` lists as prunable that are pre-push trees. NEVER a bare `git worktree prune`: with the no-log
    volume unmounted every lane tree on it is 'prunable', and prune would drop their registrations."""
    listing = runner.run(["git", "-C", repo, "worktree", "list", "--porcelain"], capture_output=True, text=True)
    return prunable_prepush_paths(str(listing.stdout or ""))


def sweep_prepush_trees(bases: Sequence[str], repo: str, runner: ProcessRunner, now: float,
                        alive: Callable[[int], bool] = _pid_alive) -> int:
    """The dead pre-push trees under `bases` removed and the registrations of their checkouts pruned from `repo`: how many
    went (`now`: the epoch the trees' ages are judged by)."""
    found = [t for base in bases if os.path.isdir(base)
             for name in sorted(os.listdir(base)) if name.startswith(TREE_PREFIX)
             for t in [_tree_of(os.path.join(base, name), now)] if t]
    dead = stale_trees(found, alive)
    for path in dead:
        drop_tree(path, repo, runner)
    for path in missing_prepush_trees(runner, repo):  # the ones whose directory was removed by hand
        drop_tree(os.path.dirname(path), repo, runner)
    return len(dead)


def sweep_dead_prepush_trees(runner: ProcessRunner, tmp: str) -> int:
    """The upkeep's sweep: the dead trees under the configured directory (else the volume's) and `tmp`, how many went."""
    bases, repo = prepush_bases(knob_prepush_dir(), tmp), os.path.dirname(TOOL_PATH)
    return sweep_prepush_trees(bases, repo, runner, wall_epoch())  # wall: the trees' ages are directory mtimes
