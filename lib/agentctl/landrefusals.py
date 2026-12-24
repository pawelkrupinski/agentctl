# agentctl, part `landrefusals`: `agentctl land`'s refusals before it starts: shared output, owner-only and the start check
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import stat
import sys
from typing import Any, TextIO
from agentctl.filelock import fcntl
from agentctl.core import print_error
from agentctl.repos import slug
from agentctl.redrepos import red_owner_only
from agentctl.fixerblockers import in_fixer
from agentctl.knobread import env_text


# ONE WAITING LAND, ONE OUTPUT FILE (2026-11-18): two subagents of one session each ran `land --until-done >
# $SCRATCH/land.log 2>&1` -- one scratchpad, so one file. The second's shell truncated the first's log, and the first's
# agent read the second's `NOT LANDED: the fast precheck refused <its id>` there as its own verdict (its own entry was
# still checking, and landed). land itself followed only its own entry; the file mixed the two. A land that waits for
# its verdict (--until-done, --follow) now holds an exclusive flock on its output file while it runs; a second one
# writing the same file does not start (exit LAND_SHARED_OUTPUT), in words no verdict uses.
LAND_SHARED_OUTPUT = 5


def output_file_shared(stream: TextIO) -> str | None:
    """When `stream` is a regular file: lock it for this process (flock, released at exit). The file's path when another
    running process holds that lock; None otherwise (a pipe, a terminal, a StringIO, or now this process's own)."""
    try:
        fd = stream.fileno()
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
    except (OSError, ValueError, AttributeError):
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return None
    except BlockingIOError:
        pass
    except OSError:  # a filesystem without flock: nothing to tell
        return None
    try:
        # F_GETPATH is macOS's alone (typeshed declares it under sys.platform == "darwin": a hasattr test left the Linux CI run's
        # pyright flagging it, 2026-12-24); elsewhere the path is the /proc link
        return (fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024).rstrip(b"\0").decode() if sys.platform == "darwin"
                else os.readlink(f"/proc/self/fd/{fd}"))
    except OSError:
        return "its output file"


def land_start_refusal(a: Any) -> Any:
    """The exit code of a land that must not start (its verdict printed), or None."""
    shared = (getattr(a, "until_done", False) or getattr(a, "follow", False)) and output_file_shared(sys.stdout)
    if shared:
        print_error(f"land did not start: another running land writes its output file {shared}, so their verdicts would mix "
            "(2026-11-18). Run it again into a file of its own -- best, no redirect at all: the Bash tool's "
            "run_in_background output is the task's own")
        return LAND_SHARED_OUTPUT
    if env_text("PREPUSH_SKIP"):
        print("NOT LANDED: PREPUSH_SKIP is set in the environment; agentctl land never skips checks. `unset PREPUSH_SKIP`.")
        return 1
    if a.repo and not os.path.isdir(a.repo):  # `--repo dashboard` (issue 20261104T154024-971c60): a verdict, never a
        # traceback -- land's --repo is the CHECKOUT to land (a short name would name a root clone, never landed from)
        print(f"NOT LANDED: --repo {a.repo} is no directory: land's --repo is the checkout (worktree) to land, a path; "
              "run land from inside your worktree, or pass its path")
        return 2
    return None


def land_owner_only(repo: Any) -> Any:
    """Whether `repo` is owner-only (red-repos.json) and this is a fixer: its push there is a deploy, the owner's."""
    try:
        owner_only = red_owner_only(slug(repo))
    except (Exception, SystemExit):
        owner_only = False
    return owner_only and in_fixer()


def land_owner_refusal(repo: str) -> int | None:
    """The exit code of a land refused because `repo` is owner-only (its verdict printed), or None."""
    if not land_owner_only(repo):
        return None
    print(f"NOT LANDED: {slug(repo)} is owner-only (red-repos.json): a red fixer never lands or pushes there. File "
          "your prepared branch with `~/bin/agentctl red owner-push <run> --note \"<what; which units restart>\"` and "
          "end with `BLOCKED ON OWNER: <its one-liner>`.")
    return 1
