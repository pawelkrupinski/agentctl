"""THE PYTHON SOURCES the quality gates hold: the tracked `.py` files under the registry's `python-roots`, a self-test
(a path holding one of `python-test-markers`) left out -- reported by nobody, held by nobody. With `setting
python-extensionless yes`, a tracked file with no extension whose first line is a `#!` naming python (a command-line tool)
is Python too. The one reader of them."""
from __future__ import annotations

import os
from typing import Dict, List, Sequence

from ratchets import config
from ratchets import tool_git


def is_held(path: str, markers: Sequence[str]) -> bool:
    return path.endswith(".py") and not any(marker in path for marker in markers)


def python_shebang(first: bytes) -> bool:
    """Whether a file's first line is a `#!` line naming python."""
    return first.startswith(b"#!") and b"python" in first


def first_line(path: str) -> bytes:
    """The file's first (at most 200) bytes up to the newline; none when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            return handle.readline(200)
    except OSError:
        return b""


def is_tool(git: tool_git.Git, path: str) -> bool:
    """A file with no extension whose first line names python."""
    return "." not in os.path.basename(path) and python_shebang(first_line(os.path.join(git.root, path)))


def held_paths(git: tool_git.Git, registry: config.Config) -> List[str]:
    """The tracked files held, sorted. ValueError when the registry names no `python-roots` (nothing would be measured)."""
    roots = registry.setting("python-roots").split()
    if not roots:
        raise ValueError("no `setting python-roots` in the registry: the gate would measure nothing")
    markers = registry.setting("python-test-markers").split()
    tools = registry.setting("python-extensionless") == "yes"
    tracked = git.lines("ls-files", "--", *roots)
    return sorted(p for p in set(tracked) if is_held(p, markers) or (tools and is_tool(git, p)))


def read(git: tool_git.Git, registry: config.Config) -> Dict[str, str]:
    """Each held file's text that is still a file in the tree (a tracked file deleted in it is none)."""
    out: Dict[str, str] = {}
    for path in held_paths(git, registry):
        full = os.path.join(git.root, path)
        if os.path.isfile(full):
            with open(full, encoding="utf-8", errors="replace") as handle:
                out[path] = handle.read()
    return out
