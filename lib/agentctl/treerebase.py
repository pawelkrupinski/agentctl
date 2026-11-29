# agentctl, part `treerebase`: a change rebased in a tree: its commits applied on a base, and the generated files that conflict only in a new round
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, List, Optional, Tuple
from agentctl.core import git
from agentctl.generated import regen_owed, without_generated
from agentctl.conflicts import union_safe
from agentctl.waitingmerge import apply_entry


def generated_round(tree: str, conflicts: List[str], base: str, moved: str,
                    new_head: Optional[str]) -> Optional[Tuple[str, List[str]]]:
    """(how, files) when a push's rebase (no regen command under the landing lock) leaves generated files only a new
    round's regeneration decides -- it conflicts only in generated files (or prose), or git merged a snapshot or
    derived file both sides changed (generated.py regen_owed: A DERIVED FILE HOLDS NOTHING) --, else None."""
    if not new_head and conflicts and not [f for f in without_generated(tree, conflicts) if not union_safe(f)]:
        return "by what conflicts with it only in generated files", conflicts
    owed = regen_owed(tree, base, moved, new_head)
    return ("under regenerated files it changes too", owed) if owed else None


def rebase_in_tree(st: Any, d: str, tree: str, e: dict[str, Any], base: str, regen: bool = True,
                   conflicts: Optional[list[str]] = None) -> tuple[Optional[str], Optional[str]]:
    """The entry's commits on base, in the tree: (head, None); (None, None) on a conflict (aborted; its files appended
    to `conflicts`); (None, via) when every commit is on base already (dropped: LANDED via that commit, never an empty
    push). regen False: a conflict in a generated file is left a conflict (waiting.py conflict_resolve)."""
    git(tree, "checkout", "-q", "--force", "--detach", base)
    how, x = apply_entry(st, d, tree, e, base, regen=regen)
    if how == "conflict":
        if conflicts is not None:
            conflicts.extend(x or [])
        return None, None
    if how in ("landed", "duplicate"):
        return None, x or "an equivalent commit"
    return git(tree, "rev-parse", "HEAD").strip(), None
