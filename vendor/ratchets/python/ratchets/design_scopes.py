"""THE INTRODUCTION (the design gate's, from the registry's `design-introductions` table): when a rule first reads code it
did not read before -- a language newly enabled, a directory newly held -- today's findings there are frozen once, as
baseline rows that only fall. The push doing so adds a `scope <path prefix>` row to the introductions table (its date, a
specific why, its limit: how many rows it freezes; the commit carries `Design:`), and in that push alone the baseline takes
the rows the measure finds under the prefix AT THE COMMIT ADDING THE ROW (less the keys that commit's exemptions table
keeps: never baseline rows), at most their value there, while they number at most the limit (`fresh_introduced`). A row first found in a later commit of the same push is judged like any new row: the
introduction freezes the state it introduces, not whatever the push brings after it. A scope's row stays, so no later
push re-freezes it.

The table is a registered `table` row of the registry (so `tables check` lints it too) holding `scope` rows only.

The Scala warnings gate shares this machinery with another row label and another cover: a `kind <kind>` row (trailer `Warnings:`)
introduces a warning kind, covering every file row of that kind (scala_warnings.py; its measure is the checkout's, never a past
commit's, because the warnings files are build output no commit holds)."""
from __future__ import annotations

import dataclasses
from typing import Callable, Dict, List, Optional

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import exemptions
from ratchets import tables
from ratchets import tool_git
from ratchets.checkout import Checkout

SCOPE = "scope"
Fresh = Callable[[str, str, baseline_ratchet.Rows, baseline_ratchet.Rows, baseline_ratchet.Follows], bool]
Measure = Callable[[str], baseline_ratchet.Rows]  # a commit -> the rows its baseline holds there (measured, kept keys left out)
Covers = Callable[[str, str, str], bool]  # (kind, key, scope) -> whether the scope introduces that baseline row


@dataclasses.dataclass(frozen=True)
class Introduction:
    """A scope the push introduces: its limit and the rows the measure finds at the commit adding its row (None: no pushed
    commit adds it -- an `update`, or a check of work not committed yet -- so the measure being judged is the introduction's)."""
    limit: float
    measured: Optional[baseline_ratchet.Rows]


def table_for(registry: config.Config, setting: str = "design-introductions") -> Optional[exemptions.Table]:
    """The introductions table the registry's `setting` names; None for none (the default). ValueError when it is no `table` row."""
    path = registry.setting(setting)
    if not path:
        return None
    entry = registry.table(path)
    if entry is None:
        raise ValueError(f"the introductions table {path} is no `table` row of the registry")
    return tables.table_of(entry)


def scopes_in(text: Optional[str], label: str = SCOPE) -> Dict[str, float]:
    """An introductions table's scopes (none where there is no table): path prefix -> its limit (the rows it freezes)."""
    return {key: limit for (kind, key), limit in exemptions.limits(text or "").items() if kind == label and limit is not None}


def introduced(now: Dict[str, float], before: List[Dict[str, float]]) -> Dict[str, float]:
    """The scopes of `now` some base in `before` did not have: those the push introduces."""
    return {scope: limit for scope, limit in now.items() if any(scope not in base for base in before)}


def under(key: str, scope: str) -> bool:
    """Whether every source of a baseline key (`<path>[:<name>]`, a directory, `<from>-><to>`) lies under `scope`."""
    return all(part.split(":", 1)[0].startswith(scope) for part in key.split("->"))


def under_path(_kind: str, key: str, scope: str) -> bool:
    """A scope covering the baseline rows whose key lies under its path prefix (the design gate's)."""
    return under(key, scope)


def pushed_bases(ranges: List[str], fork: Optional[str]) -> List[str]:
    """Where the push starts: each range's base; for `update` (no range), the branch's `fork` from the main ref, else HEAD."""
    return [rng.split("..")[0] for rng in ranges] or [fork or "HEAD"]


def introduced_scopes(checkout: Checkout, table: exemptions.Table, ranges: List[str], label: str = SCOPE) -> Dict[str, float]:
    """The scopes this push introduces: the table's rows absent at a base of the push."""
    repo = checkout.repo
    now = scopes_in(exemptions.text_of(checkout.files, table.path), label)
    bases = pushed_bases(ranges, repo.merge_base("HEAD", checkout.registry.setting("main-ref")))
    return introduced(now, [scopes_in(repo.show(base, table.path), label) for base in bases])


def introducing_commit(scope: str, ranges: List[str], path: str, repo: tool_git.GitRepo, label: str = SCOPE) -> Optional[str]:
    """The first commit of the pushed ranges whose introductions table holds `scope`; None when no pushed commit does."""
    for rng in ranges:
        for sha in repo.commits(rng, [path], reverse=True):
            if scope in scopes_in(repo.show(sha, path), label):
                return sha
    return None


def introductions(checkout: Checkout, table: exemptions.Table, ranges: List[str], measure: Optional[Measure],
                  label: str = SCOPE) -> Dict[str, Introduction]:
    """Each scope this push introduces, with the measure at the commit adding it (each such commit measured once; with no
    `measure`, the measure judged is every introduction's)."""
    scopes = introduced_scopes(checkout, table, ranges, label)
    commits = {scope: introducing_commit(scope, ranges, table.path, checkout.repo, label) for scope in scopes}
    measured: Dict[Optional[str], baseline_ratchet.Rows] = (
        {sha: measure(sha) for sha in set(commits.values()) if sha is not None} if measure is not None else {})
    return {scope: Introduction(limit, measured.get(commits[scope])) for scope, limit in scopes.items()}


def frozen_under(scope: str, rows: baseline_ratchet.Rows, covers: Covers = under_path) -> baseline_ratchet.Rows:
    """The rows under `scope` an introduction freezes (no `limit` row)."""
    return {k: v for k, v in rows.items() if k[0] != "limit" and covers(k[0], k[1], scope)}


def fresh_under(scopes: Dict[str, float]) -> Fresh:
    """`fresh_introduced` for scopes no pushed commit adds (the measure judged is the introduction's): kept for callers
    holding only the limits; the gate judges a pushed range by `fresh_introduced`."""
    return fresh_introduced({scope: Introduction(limit, None) for scope, limit in scopes.items()})


def fresh_introduced(scopes: Dict[str, Introduction], covers: Covers = under_path) -> Fresh:
    """A baseline row NEW under a scope the push introduces is admitted when the measure found it at the commit adding the
    scope, at most at its value there, while that commit's new rows under the scope number at most its limit; every
    other new row is growth, as before."""
    def fresh(kind: str, key: str, old: baseline_ratchet.Rows, new: baseline_ratchet.Rows, _follows: baseline_ratchet.Follows) -> bool:
        scope = next((s for s in scopes if covers(kind, key, s)), None)
        if scope is None:
            return False
        introduction = scopes[scope]
        frozen = frozen_under(scope, new if introduction.measured is None else introduction.measured, covers)
        added = [k for k in frozen if k not in old]
        return len(added) <= introduction.limit and new.get((kind, key), 0.0) <= frozen.get((kind, key), float("-inf"))
    return fresh


def table_problems(checkout: Checkout, table: exemptions.Table, ranges: List[str], repo: tool_git.GitRepo,
                   label: str = SCOPE, trailer: str = "Design") -> List[str]:
    """The table's rows' lint, any row that is no `label` row, and one added without its `trailer:`."""
    rows = exemptions.read(checkout.files, table.path)
    return ([f"{table.path}: {p}" for p in exemptions.row_problems(rows)]
            + [f"{table.path}: {kind} {key}: not a {label} row" for kind, key in sorted(rows) if kind != label]
            + exemptions.trailer_problems(ranges, {trailer: (label,)}, table.path, repo))
