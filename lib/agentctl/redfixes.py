# agentctl, part `redfixes`: a red's candidate fixes: queued and landed Fixes-Red changes, refuted and set-aside ones, a fix on main.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from contextlib import suppress
from typing import Any, Iterable
from agentctl.timefmt import parse_time
from agentctl.core import attempt, git
from agentctl.trailers import commit_trailer_values
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.onmain import patch_id
from agentctl.redfixread import FIX_OPEN, red_unrelated
from agentctl.fixchange import fixes_named
from agentctl.redfixcheck import fix_check, fix_reaches_red, landed_fix_commits
from agentctl.ports import InboxSink, ItemStore, QueueEntry, RunsReader
from agentctl.itemfind import open_or_kept


def commit_fixes(repo: str, sha: str, store: Any, *, runs: RunsReader, inbox: InboxSink) -> set[str]:
    """The `Fixes-Red:` values of commit sha that count as fixes (fix_check)."""
    vals = commit_trailer_values(repo, sha, "Fixes-Red")
    return fix_check(repo, sha, vals, store, runs=runs, inbox=inbox)[0] if vals else set()


def _commit_fixes(repo: Any, c: Any, store: Any, *, runs: RunsReader, trailer_fixes: dict[Any, Any], inbox: InboxSink) -> Any:
    """The runs commit c's Fixes-Red trailers name that count (cached per commit)."""
    if c not in trailer_fixes:
        trailer_fixes[c] = sorted(commit_fixes(repo, c, store, runs=runs, inbox=inbox))  # only those that count
    return trailer_fixes[c]


def entry_fixes(repo: str, e: QueueEntry, store: ItemStore, *, runs: RunsReader, trailer_fixes: dict[Any, Any], inbox: InboxSink) -> list[str]:
    """The runs a queued change says it fixes: its `fixes` (recorded at submission from its Fixes-Red trailers), else
    read again from its commits' trailers (cached per commit) -- an entry that lost the field still links its red."""
    if e.get("fixes"):
        return sorted(fixes_named(e))
    out: list[str] = []
    for c in e.get("commits") or []:
        out += _commit_fixes(repo, c, store, runs=runs, trailer_fixes=trailer_fixes, inbox=inbox)
    return out


def _recent_entry(e: Any, now: float) -> Any:
    """Queue entry e is open, or landed in the last 7 days (an unreadable stamp: not recent; no stamp at all: landed just now)."""
    return attempt(lambda: e.get("status") in FIX_OPEN or (e.get("status") == "landed" and _landed_age(e, now) < 7 * 86400), False,
                   catch=(ValueError, TypeError))


def _landed_age(e: dict[str, Any], now: float) -> float:
    """Seconds since entry e landed, by its newest stamp (none: 0)."""
    stamp = e.get("landed_at") or e.get("updated") or e.get("created")
    return now - parse_time(stamp).timestamp() if stamp else 0


def _open_untrailered(e: Any, fx: Any) -> Any:
    """An open entry naming no fix: linked only by the files it edits."""
    return not fx and e.get("status") in FIX_OPEN


def _queue_facts(repo: Any, store: Any, now: float, *, runs: RunsReader, trailer_fixes: dict[Any, Any], inbox: InboxSink) -> Any:
    """(the queue's changes that name fixes, those that name none but are open, why the queue could not be read)."""
    entries: list[Any] = []
    untrailered: list[Any] = []
    try:
        d, _c, _w = waiting_state(repo)
        for e in ChangeRecords(store, d).every():
            fx = entry_fixes(repo, e, store, runs=runs, trailer_fixes=trailer_fixes, inbox=inbox) if _recent_entry(e, now) or e.get("fixes") else None
            if fx and not red_unrelated(repo, e):
                entries.append({**e, "fixes": fx})
            elif _open_untrailered(e, fx):
                untrailered.append(e)
    except (Exception, SystemExit) as ex:  # AN UNREAD QUEUE IS NO EMPTY QUEUE (red_fix_held): said, never "nothing queued"
        return entries, untrailered, str(ex)[:200] or type(ex).__name__
    return entries, untrailered, None


def _each_red(store: Any, visit: Any) -> None:
    """visit(item) for each red item of the store (an unreadable store: those read so far)."""
    with suppress(Exception):
        for it in (open_or_kept(store, "red", ("key", "runs", "refuted", "unverified")) if store is not None else []):  # the fixes in play are that recent
            visit(it)


def _set_aside_of(data: Any) -> Any:
    return set(data.get("refuted") or []) | set(data.get("unverified") or [])


class KeyedReds:
    """What the store's red items say per red key: every run any spell of it was seen in, the fixes set aside."""

    def __init__(self) -> None:
        self.runs: dict[Any, set[str]] = {}
        self.aside: dict[Any, set[Any]] = {}

    def add(self, it: Any) -> None:
        k = it["data"].get("key") or it["id"]
        self.runs.setdefault(k, set()).update(map(str, it["data"].get("runs") or []))
        self.aside.setdefault(k, set()).update(_set_aside_of(it["data"]))

    def sorted_runs(self) -> dict[Any, list[str]]:
        """Every run seen per red key, sorted."""
        return {k: sorted(v) for k, v in self.runs.items()}

    def sorted_aside(self) -> dict[Any, list[Any]]:
        """The fixes set aside per red key, sorted; a key with none left out."""
        return {k: sorted(v) for k, v in self.aside.items() if v}


def _patch_ids(repo: Any, shas: Any) -> Any:
    """{sha: patch-id} of the shas whose patch can be read (a sha whose patch cannot be read is matched by sha alone)."""
    return {sha: pid for sha, pid in {sha: _patch_id_or_none(repo, sha) for sha in shas}.items() if pid}


def _patch_id_or_none(repo: str, sha: str) -> str | None:
    """The commit's patch-id, None when its patch cannot be read."""
    return attempt(lambda: patch_id(repo, sha), None, catch=(Exception, SystemExit))


def _landed_times(repo: Any, entries: Any) -> Any:
    """{sha: commit time} of the landed entries' shas that carry no landed_at."""
    times = {sha: _commit_time(repo, sha) for sha in shas_to_stamp(repo, entries)}
    return {sha: t for sha, t in times.items() if t is not None}


def shas_to_stamp(repo: str | None, entries: list[dict[str, Any]]) -> list[str]:
    """The landed entries' shas that carry no landed_at; none without a clone to read their times from."""
    return unstamped_shas(entries) if repo else []


def unstamped_shas(entries: list[dict[str, Any]]) -> list[str]:
    """The landed shas of the entries that carry no landed_at."""
    return [e["landed_sha"] for e in entries if e.get("landed_sha") and not e.get("landed_at")]


def _commit_time(repo: str, sha: str) -> float | None:
    """The commit time of sha; None when git failed or printed no digits."""
    r = git(repo, "log", "-1", "--format=%ct", sha, check=False)
    return float(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else None


def red_fix_facts(repo: str, store: ItemStore, now: float, *, runs: RunsReader, trailer_fixes: dict[Any, Any], inbox: InboxSink) -> dict[str, Any]:
    """What links a red to its fix: the queue's Fixes-Red changes, the Fixes-Red commits on main, and every run any
    spell of each red key was seen in (key_runs: a red whose own item lost a run -- a duplicate spell, an import --
    still meets the change that names that run)."""
    entries, untrailered, queue_unread = _queue_facts(repo, store, now, runs=runs, trailer_fixes=trailer_fixes, inbox=inbox)
    landed = attempt(lambda: landed_fix_commits(store, repo, runs=runs, inbox=inbox), [], catch=(Exception, SystemExit))
    keyed = KeyedReds()
    _each_red(store, keyed.add)
    # THE FIXES' CONTENT (simplification-2026-10-31 item 3): the patch-id of every fix commit a red could take and of
    # every fix it refuted or set aside, so a rebased copy of a refuted fix -- another sha, the same change -- counts no
    # more than the original (red_fix_of). A sha whose patch cannot be read is matched by sha alone.
    shas = {e["landed_sha"] for e in entries if e.get("landed_sha")} | {row[0] for row in landed}
    _each_red(store, lambda it: shas.update(_set_aside_of(it["data"])))
    patches = _patch_ids(repo, shas)
    landed_at = _landed_times(repo, entries)
    return {"entries": entries, "untrailered": untrailered, "landed": landed, "key_runs": keyed.sorted_runs(),
            "key_aside": keyed.sorted_aside(), "landed_at": landed_at,
            "patches": patches, "repo": repo, "queue_unread": queue_unread}


def red_refuted(d: dict[str, Any]) -> list[str]:
    """The red's refuted fixes, each once, in the order they were refuted. A list that took one sha many times (784badc4406e.3,
    2026-11-11: 2 shas stored 593 times) counts its distinct fixes, never its entries."""
    return list(dict.fromkeys(d.get("refuted") or []))


def red_refuted_with(d: dict[str, Any], sha: str) -> list[str]:
    """The red's refuted fixes (red_refuted), fix `sha` among them."""
    return red_refuted({"refuted": (d.get("refuted") or []) + [sha]})


def _workflow_runs(snap: Any, workflow: Any) -> Any:
    """The snapshot's runs on main of the workflow (gate first, then outside), newest first."""
    return next((g.get("runs") or [] for g in (snap.get("gate") or []) + (snap.get("outside") or [])
                 if g.get("name") == workflow), [])


def _newer_undecided(r: Any, own: Any, base: Any) -> Any:
    """Run r is an undecided run on main, newer than the failing run (own, whose head is base) and of another head."""
    return not (r.get("status") == "completed" or r.get("headBranch", "main") != "main" or not r.get("headSha")
                or int(r.get("databaseId") or 0) <= int(own.get("databaseId") or 0) or r["headSha"] == base)


def _reaching_commit(repo: Any, base: Any, head: Any, d: Any, *, runs: RunsReader) -> Any:
    """The first commit since base up to head that reaches red d's failing job (fix_reaches_red), else None."""
    got = git(repo, "rev-list", "--max-count=50", f"{base}..{head}", check=False)
    return next((sha for sha in listed_shas(got.returncode, got.stdout) if fix_reaches_red(repo, sha, d, runs=runs)), None)


def listed_shas(returncode: int, stdout: str) -> list[str]:
    """The shas `git rev-list` printed; none when it failed."""
    return stdout.split() if returncode == 0 else []


def red_run_on_way(d: dict[str, Any], snap: Any, repo: Any, *, runs: Any) -> Any:
    """(run, sha): an undecided run on main of red d's workflow, newer than its failing run, containing a commit since
    that run's head that reaches its failing job (fix_reaches_red) -- a fix landed with no Fixes-Red, which that run
    will prove or refute. None when there is none (or the clone cannot tell)."""
    own = d.get("last_run") or {}
    return first_reached((r, _reaching_commit(repo, own["headSha"], r["headSha"], d, runs=runs)) for r in runs_to_search(d, snap, repo))


def runs_to_search(d: dict[str, Any], snap: dict[str, Any] | None, repo: str | None) -> list[dict[str, Any]]:
    """The candidate runs of red d in snapshot snap; none without a clone to read their commits from."""
    return candidate_runs(d, snap) if repo else []


def first_reached(pairs: Iterable[tuple[dict[str, Any], Any]]) -> tuple[dict[str, Any], Any] | None:
    """The first (run, sha) pair of `pairs` that holds a sha (the later pairs are never asked for), else None."""
    return next(((r, sha) for r, sha in pairs if sha), None)


def candidate_runs(d: dict[str, Any], snap: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The runs on main of red d's workflow that are undecided and newer than its failing run (_newer_undecided); none when the
    failing run's head or the snapshot is unknown."""
    own = d.get("last_run") or {}
    base = own.get("headSha")
    if not base or not snap:
        return []
    return [r for r in _workflow_runs(snap, d.get("workflow")) if _newer_undecided(r, own, base)]


def fixes_of(repo: str, commits: list[str], store: ItemStore, *, runs: RunsReader, inbox: InboxSink) -> set[str]:
    """The run ids/numbers the commits' Fixes-Red: trailers name -- those that count as fixes (fix_check)."""
    out: set[str] = set()
    for c in commits:
        out |= commit_fixes(repo, c, store, runs=runs, inbox=inbox)  # only those that count: touching what the red's job reads (fix_check)
    return out


