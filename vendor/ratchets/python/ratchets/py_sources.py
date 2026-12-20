"""THE PYTHON SOURCES the quality gates hold: the tracked `.py` files under the registry's `python-roots`, a self-test
(a path holding one of `python-test-markers`) left out -- reported by nobody, held by nobody. The one reader of them."""
from __future__ import annotations

import os
from typing import Dict, List, Sequence

from ratchets import config
from ratchets import tool_git


def is_held(path: str, markers: Sequence[str]) -> bool:
    return path.endswith(".py") and not any(marker in path for marker in markers)


def held_paths(git: tool_git.Git, registry: config.Config) -> List[str]:
    """The tracked files held, sorted. ValueError when the registry names no `python-roots` (nothing would be measured)."""
    roots = registry.setting("python-roots").split()
    if not roots:
        raise ValueError("no `setting python-roots` in the registry: the gate would measure nothing")
    markers = registry.setting("python-test-markers").split()
    return sorted(p for p in git.lines("ls-files", "--", *roots) if is_held(p, markers))


def read(git: tool_git.Git, registry: config.Config) -> Dict[str, str]:
    """Each held file's text that is still a file in the tree (a tracked file deleted in it is none)."""
    out: Dict[str, str] = {}
    for path in held_paths(git, registry):
        full = os.path.join(git.root, path)
        if os.path.isfile(full):
            with open(full, encoding="utf-8", errors="replace") as handle:
                out[path] = handle.read()
    return out
