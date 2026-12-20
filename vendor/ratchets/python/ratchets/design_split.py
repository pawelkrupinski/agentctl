"""THE SPLIT CREDIT, measured: a `Coupling: split of <X> into <A>[, <B>]` commit's importers' fan-out rise is judged by
splits.py over both sides of the commit, each measured from its own tree (a detached worktree of the commit and of its
parent under the repository's git directory, removed after). Held by the registry's `design-split-credit yes`."""
from __future__ import annotations

import contextlib
import os
from typing import Callable, Dict, Generator, List, Set, Tuple

from ratchets import baseline_ratchet
from ratchets import collaborators
from ratchets import config
from ratchets import design_languages
from ratchets import rules_table
from ratchets import splits
from ratchets import tool_git
from ratchets.model import Module
from ratchets.seams.tool_files import Files

SPLIT_PREFIX = (("Coupling", "split of "),)
Side = Tuple[Dict[str, Module], Set[str], Dict[str, int]]


@contextlib.contextmanager
def revision_tree(git: tool_git.Git, rev: str) -> Generator[tool_git.Git, None, None]:
    """A detached worktree of `rev` under the repository's own git directory, removed after: the tree one side of a
    commit is measured in."""
    common = os.path.join(git.root, git.text("rev-parse", "--git-common-dir").strip())
    tree = os.path.join(common, "design-split", git.text("rev-parse", rev).strip())
    git.text("worktree", "add", "-q", "--detach", tree, rev)
    try:
        yield tool_git.Git(git.runner, git.env, tree)
    finally:
        git.ok("worktree", "remove", "--force", tree, quiet=True)


def measured_side(git: tool_git.Git, files: Files, registry: config.Config, asked: Set[str], rules: rules_table.Rules) -> Side:
    """One side of a split commit: its modules, the collaborators among them and each module's fan-out."""
    found = design_languages.read(git, files, registry, asked, [])
    modules = {path: module for language_modules in found.values() for path, module in language_modules.items()}
    collaborating = collaborators.collaborators(modules, rules)
    return modules, collaborating, {path: collaborators.fanout(module, collaborating) for path, module in modules.items()}


def split_check_for(git: tool_git.Git, files: Files, registry: config.Config, rules: rules_table.Rules,
                    asked: Set[str]) -> Callable[[str, List[str], List[baseline_ratchet.Grown]], List[str]]:
    """Spec.split_check: the split credit over both sides of the `split of` commit `sha`, for the asked languages' rows it grew."""
    def check(sha: str, values: List[str], grown: List[baseline_ratchet.Grown]) -> List[str]:
        held = {design_languages.language_of(registry, key) for _kind, key, _old, _new in grown} & asked
        with revision_tree(git, f"{sha}^") as before, revision_tree(git, sha) as after:
            base = measured_side(before, files, registry, held, rules)
            head = measured_side(after, files, registry, held, rules)
        return splits.refusals_any(values, grown, ((base[0], head[0]), (base[1], head[1]), (base[2], head[2])))
    return check
