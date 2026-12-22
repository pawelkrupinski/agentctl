# agentctl, part `livefiles`: THE LEAF the live registry reads files through: globs, stats and the Claude projects root, one touch each
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files): live.py decides, this module touches the disk.

import glob
import os
from dataclasses import dataclass
from agentctl.claudefiles import claude_projects_root


@dataclass(frozen=True)
class TranscriptStat:
    """What a stat of a transcript path tells: where it really is (after symlinks), whether it is a regular file and
    whether this user owns it."""
    real: str
    is_file: bool
    owned: bool


def glob_paths(pattern: str) -> list[str]:
    return glob.glob(pattern)


def stat_transcript(path: str) -> TranscriptStat | None:
    """The TranscriptStat of path; None when it cannot be stat'ed."""
    try:
        real = os.path.realpath(path)
        return TranscriptStat(real, os.path.isfile(real), os.stat(real).st_uid == os.getuid())
    except (OSError, ValueError):
        return None


def real_projects_root() -> str:
    """The Claude projects root after symlinks, ending in the path separator (a prefix test over it)."""
    return os.path.realpath(claude_projects_root()).rstrip(os.sep) + os.sep


def lstat_owned(path: str) -> bool:
    """Whether this user owns path itself (not through a symlink); False when it cannot be stat'ed."""
    try:
        return os.lstat(path).st_uid == os.getuid()
    except OSError:
        return False


def existing_file(path: str | None) -> str | None:
    """path when it is a file, else None."""
    return path if path and os.path.isfile(path) else None


def session_in_project(session: str, slug: str) -> str | None:
    """The transcript of session in the project dir named slug (Claude Code's slug of a working directory); None when
    there is no slug or no such file."""
    return existing_file(os.path.join(claude_projects_root(), slug, f"{session}.jsonl") if slug else None)
