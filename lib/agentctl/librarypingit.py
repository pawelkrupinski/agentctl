# agentctl, part `librarypingit`: LibraryPins over git -- the consumer's VENDORED.tsv at origin/main, ancestry in agentctl's own fetched mirror of the library
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.core import git, remote
from agentctl.gitrepo import commit_known, is_ancestor
from agentctl.clones import fetch_main
from agentctl.repos import red_repo_clone
from agentctl.paths import state_root
from agentctl.librarypin import LIBRARIES, PIN_FILE, Containment, Pin, parse_pin, pin_of_tree


class GitLibraryPins:
    """The leaf: reads the consumer's pin from its clone's `<remote>/main` (VENDORED.tsv, or a submodule's gitlink), and ancestry in agentctl's MIRROR of the library
    under `mirrors` (a bare, blob-less clone of its public repository, FETCHED whenever it lacks a commit asked about). On
    2026-12-21 red afc0be1f2e12 read `the ratchets clone cannot compare it` -- ci-runner has no checkout of the library,
    and the laptop's ~/projects/ratchets was never fetched, so a pin newer than its last fetch (v0.26.4) stayed unknown:
    the wait could never be satisfied. The mirror is the one clone asked, here and there."""

    def __init__(self, mirrors: str | None = None) -> None:
        self.mirrors = mirrors

    def pin(self, consumer: str, library: str) -> Pin | None:
        clone = red_repo_clone(consumer)
        if not clone:
            return None
        fetch_main(clone)  # origin/main as it is now: the bump may have landed this minute
        r = git(clone, "show", f"{remote()}/main:vendor/{library}/{PIN_FILE}", check=False)
        if r.returncode == 0:
            return parse_pin(str(r.stdout))
        # a consumer with no VENDORED.tsv pins the library as a git submodule: the gitlink of its vendor dir
        tree = git(clone, "ls-tree", f"{remote()}/main", f"vendor/{library}", check=False)
        return pin_of_tree(str(tree.stdout)) if tree.returncode == 0 else None

    def contains(self, library: str, fix: str, pinned: str) -> Containment:
        root = self.mirror(library, fix, pinned)
        if not (root and commit_known(root, fix) and commit_known(root, pinned)):
            return Containment.UNKNOWN
        return Containment.CONTAINED if is_ancestor(root, fix, pinned) else Containment.NOT_CONTAINED

    def mirror(self, library: str, fix: str, pinned: str) -> str | None:
        """agentctl's mirror of the library, made or fetched when it lacks either commit; None when it cannot be made."""
        path = os.path.join(self.mirrors or state_root("libraries"), f"{library}.git")
        if not os.path.isdir(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            made = git(os.path.dirname(path), "clone", "--quiet", "--bare", "--filter=blob:none", LIBRARIES[library].url, path,
                       check=False, timeout=300)
            return path if made.returncode == 0 else None
        if not (commit_known(path, fix) and commit_known(path, pinned)):
            git(path, "fetch", "--quiet", "--tags", "origin", "+refs/heads/*:refs/heads/*", check=False, timeout=300)
        return path
