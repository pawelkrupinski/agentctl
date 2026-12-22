# agentctl, part `fixersessionio`: THE LEAF a fixer's background claude session is reached through: claude's config dir, its transcripts, its CLI
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files, process, env): fixersession decides, this module touches the machine.

import os
import subprocess
from collections.abc import Iterator
from typing import Any
from agentctl.procrunner import process_runner

# what running claude may fail with before it answers: it cannot be started, or it outlasts its bound
PROCESS_ERRORS = (OSError, subprocess.TimeoutExpired)


def claude_config_dir() -> str | None:
    """$CLAUDE_CONFIG_DIR, None when it is not set."""
    return os.environ.get("CLAUDE_CONFIG_DIR")


def dir_exists(path: str) -> bool:
    return os.path.isdir(path)


def path_exists(path: str | None) -> bool:
    return bool(path) and os.path.exists(str(path))


def file_stamp(path: str) -> tuple[int, float]:
    """(size, mtime) of the file at path; OSError when it cannot be stat'ed."""
    return os.path.getsize(path), os.path.getmtime(path)


def transcript_lines(path: str | None, missing_ok: bool = False) -> Iterator[str]:
    """The lines of the transcript at path, read as they are asked for; OSError for one that cannot be read (a missing one
    too, unless missing_ok: it has none)."""
    try:
        with open(path or "", errors="replace") as f:
            yield from f
    except FileNotFoundError:
        if not missing_ok:
            raise


def transcript_lines_quiet(path: str | None) -> Iterator[str]:
    """The lines of the transcript at path as far as they can be read: it ends at the first one that cannot (best effort)."""
    try:
        with open(path or "", errors="replace") as f:
            yield from f
    except (OSError, TypeError):
        return


def run_process(argv: list[str], **kw: object) -> "subprocess.CompletedProcess[Any]":
    """The CompletedProcess of argv, its output captured, its stdin closed (kw: what subprocess.run takes: timeout, cwd,
    env, text); OSError or subprocess.TimeoutExpired (PROCESS_ERRORS) when it cannot be run in time."""
    return process_runner().run(argv, stdin=subprocess.DEVNULL, capture_output=True, **kw)


def set_env(name: str, value: str) -> None:
    os.environ[name] = value


def pop_env(name: str) -> str | None:
    """The variable's value, removed from the environment; None when it was not set."""
    return os.environ.pop(name, None)
