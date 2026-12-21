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


def tracked_paths(git: tool_git.Git, registry: config.Config, markers: Sequence[str]) -> List[str]:
    """The tracked Python files under `python-roots`, sorted, a self-test among them unless a path holding one of `markers` is left
    out. ValueError when the registry names no `python-roots` (nothing would be measured)."""
    roots = registry.setting("python-roots").split()
    if not roots:
        raise ValueError("no `setting python-roots` in the registry: the gate would measure nothing")
    tools = registry.setting("python-extensionless") == "yes"
    return sorted(p for p in set(git.lines("ls-files", "--", *roots)) if is_held(p, markers) or (tools and is_tool(git, p)))


def held_paths(git: tool_git.Git, registry: config.Config) -> List[str]:
    """The tracked files held, sorted: no self-test. ValueError when the registry names no `python-roots`."""
    return tracked_paths(git, registry, registry.setting("python-test-markers").split())


def all_paths(git: tool_git.Git, registry: config.Config) -> List[str]:
    """Every tracked Python file under `python-roots`, self-tests too (what a consumer's family measure reads), sorted."""
    return tracked_paths(git, registry, ())


def read_of(git: tool_git.Git, paths: Sequence[str]) -> Dict[str, str]:
    """Each path's text that is still a file in the tree (a tracked file deleted in it is none)."""
    out: Dict[str, str] = {}
    for path in paths:
        full = os.path.join(git.root, path)
        if os.path.isfile(full):
            with open(full, encoding="utf-8", errors="replace") as handle:
                out[path] = handle.read()
    return out


def read(git: tool_git.Git, registry: config.Config) -> Dict[str, str]:
    """Each held file's text that is still a file in the tree (a tracked file deleted in it is none)."""
    return read_of(git, held_paths(git, registry))


def read_all(git: tool_git.Git, registry: config.Config) -> Dict[str, str]:
    """Each Python file's text, self-tests too (`all_paths`), that is still a file in the tree."""
    return read_of(git, all_paths(git, registry))
