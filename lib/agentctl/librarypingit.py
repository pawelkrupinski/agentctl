# agentctl, part `librarypingit`: LibraryPins over git -- the consumer's VENDORED.tsv at origin/main, ancestry in the library's checkout
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.core import git, remote
from agentctl.gitrepo import commit_known, is_ancestor
from agentctl.clones import fetch_main
from agentctl.repos import red_repo_clone
from agentctl.librarypin import LIBRARIES, PIN_FILE, Containment, Pin, parse_pin


class GitLibraryPins:
    """The leaf: reads the consumer's pin from its clone's `<remote>/main` and asks the library's checkout about ancestry."""

    def pin(self, consumer: str, library: str) -> Pin | None:
        clone = red_repo_clone(consumer)
        if not clone:
            return None
        fetch_main(clone)  # origin/main as it is now: the bump may have landed this minute
        r = git(clone, "show", f"{remote()}/main:vendor/{library}/{PIN_FILE}", check=False)
        return parse_pin(str(r.stdout)) if r.returncode == 0 else None

    def contains(self, library: str, fix: str, pinned: str) -> Containment:
        root = os.path.expanduser(LIBRARIES[library])
        if not (commit_known(root, fix) and commit_known(root, pinned)):
            return Containment.UNKNOWN
        return Containment.CONTAINED if is_ancestor(root, fix, pinned) else Containment.NOT_CONTAINED
