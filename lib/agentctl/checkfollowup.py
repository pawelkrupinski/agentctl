# agentctl, part `checkfollowup`: WHAT HAPPENED AFTER A REFUSAL -- cleared on re-check with no change, fixed by code or tests, fixed by bookkeeping only, or dropped -- classified from the next attempt's diff and recorded once
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# A REAL CATCH (the owner, 2026-12-03) is a refusal the change was then fixed for by a code or test commit, or was
# dropped after. Not a flake (a later pass on the SAME sha), not infra, not a bookkeeping fix (the next sha differs only in
# baselines, stamp-carry rows, regenerated snapshots, or in no file at all: a trailer). The follow-up is recorded the
# moment it is known, as a record of its own (`source: followup`, `outcome` its class), so the verdict is a count over
# records, never a reconstruction. A refusal answered by a pass on ANOTHER sha whose git TREE is the same (a rebase, a message
# amend: no code changed) is a flake too, `cleared` with `cleared_by: tree` (STATS QUALITY (a), 2026-12-06); a refusal whose
# trees are not known yet (the pass's lookup budget) waits. Such a record has the key `followup:<red key>:tree` and
# supersedes the older `followup:<red key>` of the same refusal (current_followups), so a backfill never double counts. An unresolved refusal younger than FOLLOWUP_WINDOW waits for its next attempt.

import re
from typing import Callable, Iterable, Optional
from agentctl.answer import Answer
from agentctl.checkcoverage import coverage_key
from agentctl.checklog import CheckLog
from agentctl.checkrecord import CHECK_REDS, CheckRec
from agentctl.checktrees import TREE_GONE

FOLLOWUP_WINDOW = 48 * 3600  # s a refusal waits for the change's next attempt before it counts as dropped
FOLLOWUP_KEY = "followup2:"  # `followup:` records (2026-12-06 and before) grouped a check's shards as one and are ignored: the sync derives these afresh
FOLLOWUPS = ("cleared", "fix_code", "fix_bookkeeping", "dropped")
BOOKKEEPING = re.compile(r"(^|/)[^/]*baseline[^/]*\.tsv$|stamp-carry|gating-checks\.tsv|(^|/)expected-[^/]*\.(html|txt)$|"
                         r"read-model-snapshot\.json$|coupling-collaborators\.tsv|(^|/)[^/]*-ranges\.tsv$")


def change_slug(change_id: Optional[str]) -> str:
    """The change a queue entry or a check branch names, across its attempts: `20261203-114132-movies-picturehouse-8667d9`
    and `verify-<sha>-...` -> `movies-picturehouse` (every re-land of one worktree is a new entry id)."""
    s = re.sub(r"^verify-[0-9a-f]{40}-", "", change_id or "")
    return re.sub(r"-[0-9a-f]{6}$", "", re.sub(r"^\d{8}-\d{6}-", "", s))


def bookkeeping_only(paths: Optional[list[str]]) -> bool:
    """The diff between two attempts touches nothing but bookkeeping (an empty diff, a trailer amend, is bookkeeping too);
    a diff that could not be read (None) is NOT: it is taken for a code fix, the cautious side of a catch count."""
    return paths is not None and all(BOOKKEEPING.search(p) for p in paths)


def _later_pass(rows: list[CheckRec], i: int, same_sha: bool) -> Optional[CheckRec]:
    """The first later pass of the refused record rows[i]: on the same sha (a re-check with no change), or on another one
    within FOLLOWUP_WINDOW (the change's next attempt)."""
    red = rows[i]
    return next((x for x in rows[i + 1:] if x["outcome"] == "pass" and _same_sha(red, x) == same_sha
                 and (same_sha or _within(red, x))), None)


def _same_sha(a: CheckRec, b: CheckRec) -> bool:
    """Both commits are known and the same (a precheck read from a log has no sha: it is never a re-check of the same one)."""
    return bool(a.get("sha")) and a.get("sha") == b.get("sha")


def _within(red: CheckRec, later: CheckRec) -> bool:
    return float(later.get("start") or 0) - float(red.get("end") or 0) < FOLLOWUP_WINDOW


def _same_tree(a: Optional[str], b: Optional[str], trees: Callable[[str], Optional[str]]) -> Answer:
    """Whether both commits have the same git tree; UNKNOWN while either's tree is not known yet (a record with no sha
    has no tree: NO)."""
    if not a or not b:
        return Answer.NO
    ta, tb = trees(a), trees(b)
    if ta is None or tb is None:
        return Answer.UNKNOWN
    return Answer.of(ta != TREE_GONE and ta == tb)


def followup_of(rows: list[CheckRec], i: int, now: float, paths_between: Callable[[str, str], Optional[list[str]]],
                trees: Callable[[str], Optional[str]]) -> Optional[tuple[str, Optional[str], Optional[str]]]:
    """(class, next sha, cleared_by `sha` | `tree` | None) of the refusal rows[i] among its check's records on one change
    (oldest first), None while it is still waiting for a next attempt or for the trees to compare."""
    if _later_pass(rows, i, True):
        return "cleared", rows[i].get("sha"), "sha"
    nxt = _later_pass(rows, i, False)
    if nxt:
        same = _same_tree(rows[i].get("sha"), nxt.get("sha"), trees)
        if same is Answer.UNKNOWN:
            return None
        if same is Answer.YES:
            return "cleared", nxt.get("sha"), "tree"
        paths = paths_between(str(rows[i].get("sha")), str(nxt.get("sha")))
        return ("fix_bookkeeping" if bookkeeping_only(paths) else "fix_code"), nxt.get("sha"), None
    return ("dropped", None, None) if now - float(rows[i].get("end") or 0) >= FOLLOWUP_WINDOW else None


def _grouped(records: Iterable[CheckRec]) -> dict[tuple[str, str, str], list[CheckRec]]:
    """The landing and precheck records by (coverage key, the check's own name, change), oldest first. The own name keeps
    a shard `check (identity 1/4)` apart from its siblings, which the coverage key folds: another shard's pass clears nothing."""
    groups: dict[tuple[str, str, str], list[CheckRec]] = {}
    for r in records:
        if r.get("source") != "followup" and r.get("scope") in ("landing", "laptop"):
            groups.setdefault((coverage_key(r["level"], r["source"], r["check"]), r["check"], change_slug(r.get("id"))), []).append(r)
    return {k: sorted(v, key=lambda r: float(r.get("start") or 0)) for k, v in groups.items()}


FOLLOWUP_COPIED = ("schema", "workflow", "scope", "check", "id", "sha", "branch", "host", "start", "end", "level", "run_id", "attempt", "note")


def _followup_record(r: CheckRec, ckey: str, known: tuple[str, Optional[str], Optional[str]]) -> CheckRec:
    tree = known[2] == "tree"
    return {**{k: r.get(k) for k in FOLLOWUP_COPIED}, "key": f"{FOLLOWUP_KEY}{r['key']}" + (":tree" if tree else ""),
            "source": "followup", "ckey": ckey, "cleared_by": known[2],
            "outcome": known[0], "kind": r["outcome"], "refused": r.get("refused"), "next_sha": known[1],
            "of_source": r["source"], "duration_s": None, "queue_s": None}


def current_followups(follows: Iterable[CheckRec]) -> list[CheckRec]:
    """The follow-ups without the legacy `followup:` records (a shard's refusal read as cleared by a sibling shard's pass) and
    without those a `:tree` record of the same refusal supersedes (a tree-cleared refusal first read as a fix)."""
    follows = [f for f in follows if str(f["key"]).startswith(FOLLOWUP_KEY)]
    superseded = {str(f["key"]).removesuffix(":tree") for f in follows if str(f["key"]).endswith(":tree")}
    return [f for f in follows if str(f["key"]) not in superseded]


def followup_records(records: Iterable[CheckRec], now: float, paths_between: Callable[[str, str], Optional[list[str]]],
                     trees: Callable[[str], Optional[str]]) -> list[CheckRec]:
    """One follow-up record per refusal (red test or ratchet) of a landing check or the fast precheck whose follow-up is known."""
    out: list[CheckRec] = []
    for (ckey, _, _), rows in _grouped(records).items():
        for i, r in enumerate(rows):
            known = followup_of(rows, i, now, paths_between, trees) if r["outcome"] in CHECK_REDS else None
            if known:
                out.append(_followup_record(r, ckey, known))
    return out


def followup_sync(log: CheckLog, now: float, paths_between: Callable[[str, str], Optional[list[str]]],
                  trees: Callable[[str], Optional[str]]) -> list[CheckRec]:
    """Append the follow-ups the log does not hold yet (idempotent by key); the records appended are returned so the caller ships them."""
    have = log.keys()
    new = [f for f in followup_records(log.read(0.0), now, paths_between, trees) if f["key"] not in have]
    log.append(new)
    return new
