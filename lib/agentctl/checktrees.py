# agentctl, part `checktrees`: THE COMMIT TREES -- a commit's git tree sha, asked of GitHub once (a tree never changes) and kept, so two commits can be told identical in content
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# STATS QUALITY (the owner, 2026-12-03): a check that went red, then green on a commit with the SAME TREE (a rebase, an amend of
# the message) is a flake: no code changed. The lookup is asked per commit, cached forever (`TREE_GONE` for a commit GitHub no
# longer has), and bounded per pass (`budget`): past it a commit's tree is None, "not known yet", and nothing is remembered.

import subprocess
from typing import Callable, Optional, Protocol
from agentctl.paths import state_root
from agentctl.statefile import read_record, write_json

TREE_GONE = ""  # the cached answer for a commit GitHub no longer has


class TreeCache(Protocol):
    def get(self, sha: str) -> Optional[str]: ...

    def put(self, sha: str, tree: str) -> None: ...


class InMemoryTreeCache:
    def __init__(self) -> None:
        self._trees: dict[str, str] = {}

    def get(self, sha: str) -> Optional[str]:
        return self._trees.get(sha)

    def put(self, sha: str, tree: str) -> None:
        self._trees[sha] = tree


class FileTreeCache:
    """sha -> tree as <state root>/checkstats/trees.json (read and rewritten whole: a few hundred short lines)."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or state_root("checkstats", "trees.json")

    def _all(self) -> dict[str, str]:
        got = read_record(self.path, {})
        return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}

    def get(self, sha: str) -> Optional[str]:
        return self._all().get(sha)

    def put(self, sha: str, tree: str) -> None:
        write_json(self.path, {**self._all(), sha: tree})


class TreeLookup:
    """`lookup(sha)`: the commit's tree, TREE_GONE when GitHub has no such commit, None when the pass's budget of asks is spent
    or the ask failed (the budget is paid either way, and nothing is remembered)."""

    def __init__(self, fetch: Callable[[str], Optional[str]], cache: TreeCache, budget: int) -> None:
        self._fetch, self._cache, self._budget = fetch, cache, budget

    def __call__(self, sha: str) -> Optional[str]:
        known = self._cache.get(sha)
        if known is not None:
            return known
        if self._budget <= 0:
            return None
        self._budget -= 1
        try:
            tree = self._fetch(sha) or TREE_GONE
        except (RuntimeError, OSError, subprocess.SubprocessError):  # a refusal that says nothing of the commit: asked again next pass
            return None
        self._cache.put(sha, tree)
        return tree
