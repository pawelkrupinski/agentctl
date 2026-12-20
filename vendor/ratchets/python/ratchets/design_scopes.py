"""THE INTRODUCTION (the design gate's, from the registry's `design-introductions` table): when a rule first reads code it
did not read before -- a language newly enabled, a directory newly held -- today's findings there are frozen once, as
baseline rows that only fall. The push doing so adds a `scope <path prefix>` row to the introductions table (its date, a
specific why, its limit: how many rows it freezes; the commit carries `Design:`), and in that push alone the baseline takes
up to that many NEW rows under the prefix (`fresh_under`). A scope's row stays, so no later push re-freezes it.

The table is a registered `table` row of the registry (so `tables check` lints it too) holding `scope` rows only."""
from __future__ import annotations

from typing import Callable, Dict, List, Optional

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import exemptions
from ratchets import tables
from ratchets import tool_git
from ratchets.checkout import Checkout

SCOPE = "scope"
Fresh = Callable[[str, str, baseline_ratchet.Rows, baseline_ratchet.Rows, baseline_ratchet.Follows], bool]


def table_for(registry: config.Config) -> Optional[exemptions.Table]:
    """The introductions table the registry names; None for none (the default). ValueError when it is no `table` row."""
    path = registry.setting("design-introductions")
    if not path:
        return None
    entry = registry.table(path)
    if entry is None:
        raise ValueError(f"the introductions table {path} is no `table` row of the registry")
    return tables.table_of(entry)


def scopes_in(text: Optional[str]) -> Dict[str, float]:
    """An introductions table's scopes (none where there is no table): path prefix -> its limit (the rows it freezes)."""
    return {key: limit for (kind, key), limit in exemptions.limits(text or "").items() if kind == SCOPE and limit is not None}


def introduced(now: Dict[str, float], before: List[Dict[str, float]]) -> Dict[str, float]:
    """The scopes of `now` some base in `before` did not have: those the push introduces."""
    return {scope: limit for scope, limit in now.items() if any(scope not in base for base in before)}


def under(key: str, scope: str) -> bool:
    """Whether every source of a baseline key (`<path>[:<name>]`, a directory, `<from>-><to>`) lies under `scope`."""
    return all(part.split(":", 1)[0].startswith(scope) for part in key.split("->"))


def pushed_bases(ranges: List[str], fork: Optional[str]) -> List[str]:
    """Where the push starts: each range's base; for `update` (no range), the branch's `fork` from the main ref, else HEAD."""
    return [rng.split("..")[0] for rng in ranges] or [fork or "HEAD"]


def introduced_scopes(checkout: Checkout, table: exemptions.Table, ranges: List[str]) -> Dict[str, float]:
    """The scopes this push introduces: the table's rows absent at a base of the push."""
    repo = checkout.repo
    now = scopes_in(exemptions.text_of(checkout.files, table.path))
    bases = pushed_bases(ranges, repo.merge_base("HEAD", checkout.registry.setting("main-ref")))
    return introduced(now, [scopes_in(repo.show(base, table.path)) for base in bases])


def fresh_under(scopes: Dict[str, float]) -> Fresh:
    """A baseline row NEW under a scope the push introduces is admitted while that scope's new rows number at most its
    limit; every other new row is growth, as before."""
    def fresh(kind: str, key: str, old: baseline_ratchet.Rows, new: baseline_ratchet.Rows, _follows: baseline_ratchet.Follows) -> bool:
        scope = next((s for s in scopes if under(key, s)), None)
        added = [k for k in new if scope is not None and k[0] != "limit" and k not in old and under(k[1], scope)]
        return scope is not None and len(added) <= scopes[scope]
    return fresh


def table_problems(checkout: Checkout, table: exemptions.Table, ranges: List[str], repo: tool_git.GitRepo) -> List[str]:
    """The table's rows' lint, any row that is no scope row, and a scope added without the `Design:` trailer."""
    rows = exemptions.read(checkout.files, table.path)
    return ([f"{table.path}: {p}" for p in exemptions.row_problems(rows)]
            + [f"{table.path}: {kind} {key}: not a {SCOPE} row" for kind, key in sorted(rows) if kind != SCOPE]
            + exemptions.trailer_problems(ranges, {"Design": (SCOPE,)}, table.path, repo))
