"""WHERE A KEY'S SOURCES WENT, pure: a key re-keyed to where its sources moved (`moved_key`, `moved_from`), and the brand-new family a rename does not make (`new_family_within_limit`). Split from the
baseline ratchet engine (baseline_ratchet.py), which re-exports these names; git's own answer is git_renames.py's."""
from __future__ import annotations

from typing import Dict, Optional, Protocol, Tuple, TypeVar

Rows = Dict[Tuple[str, str], float]
N = TypeVar("N", int, float)


class Follows(Protocol):
    """What moved_key and moved_from read of a rename source: where a path went (Renames, or one diff between two refs)."""

    def follow(self, path: str) -> Optional[str]: ...


def moved_key(key: str, renames: Follows) -> Optional[str]:
    """`key` with each of its sources (`<path>:<name>`, `<path>`, `<path>|<path>...`) replaced by where git renamed it,
    the function or class name kept; None when a source is gone with no rename."""
    paths, sep, name = key.partition(":")
    followed = [renames.follow(p) for p in paths.split("|")]
    return None if None in followed else "|".join(sorted(p for p in followed if p)) + sep + name


FAMILY_COMPONENTS = ("family-clones", "family-concepts", "family-bypass", "family-over-limit", "family-drift")  # families.COMPONENTS
FAMILY_KINDS = ("family",) + FAMILY_COMPONENTS  # a family's score, then its smell components (every language's family ratchet)


def new_family_within_limit(kind: str, key: str, old: Rows, new: Rows, follows: "Follows") -> bool:
    """Whether `key`'s `kind` row is a BRAND-NEW family's, admitted past its kind's limit: the family has no `family` row in
    `old`, is no move of a family that had one (a moved family keeps its old rows' values, so its rise is no new family's),
    and its score in `new` is at or below the `family` limit (2026-12-15: a new family within the limit is recorded, smell
    components and all; one past it is refused). Spec.fresh of every language's family ratchet."""
    score = new.get(("family", key))
    if kind not in FAMILY_KINDS or score is None or ("family", key) in old:
        return False
    return not moved_family(key, old, new, follows) and score <= old.get(("limit", "family"), new.get(("limit", "family"), 0.0))


def moved_family(key: str, old: Rows, new: Rows, follows: "Follows") -> bool:
    """Whether `key` is where a family of `old`, no longer measured in `new`, went (its root renamed)."""
    present = {k for (kd, k) in new if kd == "family"}
    return any(kd == "family" and k not in present and moved_key(k, follows) == key for (kd, k) in old)


def moved_from(key: str, value: N, before: Dict[str, N], present: Dict[str, N], renames: Follows) -> Optional[str]:
    """The row `key` is a MOVE of: a row of `before` no longer `present` whose sources git renamed to `key`'s, the name
    unchanged, at or above `value` (a moved source re-keys its rows, and the move adds nothing). None for none."""
    return next((old for old, was in sorted(before.items())
                 if old not in present and moved_key(old, renames) == key and was >= value), None)
