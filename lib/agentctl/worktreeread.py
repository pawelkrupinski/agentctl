# agentctl, part `worktreeread`: THE LEAF the status page reads a worktree through: its git dir's files, git's output, a transcript's signature
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files, process, env, clock): statusagents decides, this module touches the world.

import os
import subprocess
import time
from agentctl.procrunner import process_runner

# what one background read of a worktree may fail with: its files, or git (the status page shows it as `git_error`)
READ_ERRORS = (OSError, subprocess.SubprocessError)


def read_text(path: str) -> str:
    """The text of the file at path; OSError when it cannot be read."""
    with open(path) as f:
        return f.read()


def read_text_if_file(path: str) -> str | None:
    """The text of the file at path, None when there is no such file; OSError when it exists and cannot be read."""
    return read_text(path) if os.path.isfile(path) else None


def read_first_text(paths: list[str]) -> str | None:
    """The text of the first of paths that can be read, None when none can."""
    for path in paths:
        try:
            return read_text(path)
        except OSError:
            continue
    return None


def worktree_dir_exists(path: str | None) -> bool:
    return bool(path) and os.path.isdir(str(path))


def file_signature(path: str) -> tuple[int, float] | None:
    """(size, mtime) of the file at path, None when it cannot be stat'ed (or is no path)."""
    try:
        return os.path.getsize(path), os.stat(path).st_mtime
    except (OSError, TypeError):
        return None


def run_git(wt: str, args: list[str], timeout: float) -> str:
    """git's stdout of `git -C wt args` (never prompting, never taking an optional lock), '' when it fails."""
    r = process_runner().run(["git", "-C", wt, *args], capture_output=True, text=True, timeout=timeout,
                             stdin=subprocess.DEVNULL, env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0"))
    return str(r.stdout) if r.returncode == 0 else ""


def local_clock_time(epoch: float) -> str:
    """The local HH:MM:SS of an epoch."""
    return time.strftime("%H:%M:%S", time.localtime(epoch))
