"""GIT'S RENAMES: the leaf that asks git (and the tree) where a source that is no longer in the tree went, followed hop by hop.
The pure side, re-keying a baseline row to where its source went, is renames.py."""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Set

from ratchets import tool_git


def rename_target(fields: List[str], path: str) -> Optional[str]:
    """Where `path` went in a `git diff -M --name-status -z` split on NUL (`R<score>`, old, new triples), None if it did not."""
    renames: Dict[str, str] = {fields[i + 1]: fields[i + 2] for i in range(len(fields) - 2) if fields[i].startswith("R")}
    return renames.get(path)


class Renames:
    """Where git's rename detection says a source that is no longer in the tree went: the commit that deleted it,
    diffed against its parent with `-M` (content similarity, git's default 50%), followed hop by hop until a source in
    the tree. A path still in the tree stays itself; one git saw deleted, not renamed, has no target (None)."""

    def __init__(self) -> None:
        self.known: Dict[str, Optional[str]] = {}

    def follow(self, path: str) -> Optional[str]:
        if path not in self.known:
            self.known[path] = self.trace(path)
        return self.known[path]

    @staticmethod
    def trace(path: str) -> Optional[str]:
        seen: Set[str] = set()
        while not os.path.exists(path):
            if path in seen:
                return None
            seen.add(path)
            moved = Renames.hop(path)
            if moved is None:
                return None
            path = moved
        return path

    @staticmethod
    def hop(path: str) -> Optional[str]:
        """The path the commit that deleted `path` renamed it to, None when git saw it deleted, not renamed."""
        git = tool_git.Git.here()
        deleted = git.text("log", "-1", "--no-renames", "--diff-filter=D", "--format=%H", "--", path).strip()
        if not deleted:
            return None
        return rename_target(git.text("diff", "-M", "--name-status", "-z", f"{deleted}^", deleted).split("\0"), path)


