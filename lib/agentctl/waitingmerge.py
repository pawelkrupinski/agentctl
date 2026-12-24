# agentctl, part `waitingmerge`: applying a waiting entry on main: the records it regenerates, its landed drops, its commits applied
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git, remote
from agentctl.ports import ItemStore
from agentctl.gitrepo import is_ancestor
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.conflicts import pick


def carry_dropped_line(entry_id: str, skipped: list[tuple[str, str]]) -> str:
    """The log line of the step's own commits left out of a build: their short shas and why."""
    return (f"{entry_id}: dropped the step's own commit(s) {', '.join(f'{c[:10]} ({why})' for c, why in skipped)}: "
            "its stamps bump, the change lands")


def autoresolved_line(entry_id: str, resolved: list[dict[str, Any]]) -> str:
    """The log line of the source conflicts resolved in the batch: each file and its hunks."""
    return (f"{entry_id}: auto-resolved in the batch, its full check the verification: "
            + "; ".join(f"{m['file']} ({', '.join(m['hunks'])})" for m in resolved))


def record_autoresolved(d: Any, e: dict[str, Any], resolved: Any, conflict: Any, now: float) -> None:
    """A SOURCE CONFLICT IS RESOLVED IN THE BATCH: what it took, kept on the entry for the author and bisect."""
    if resolved and not conflict:
        e["autoresolved"] = resolved
        wlog(d, autoresolved_line(e["id"], resolved), now)
    else:
        e.pop("autoresolved", None)


def record_regenerated(e: dict[str, Any], regenerated: Any) -> None:
    """Resolved by regeneration in this build (GENERATED FILES ARE NO OVERLAP): a failure is not its own."""
    if regenerated:
        e["regenerated"] = sorted(regenerated)
    else:
        e.pop("regenerated", None)


def record_carry_dropped(d: Any, e: dict[str, Any], skipped: Any, conflict: Any, now: float) -> None:
    """THE STEP'S OWN COMMIT IS NEVER THE CHANGE'S (generated.py): the repo's step commits left out of this build, kept on
    the entry and said in its log -- the change's stamps bump, it is not rejected."""
    if skipped and not conflict:
        e["carry_dropped"] = [c for c, _why in skipped]
        wlog(d, carry_dropped_line(e["id"], skipped), now)
    else:
        e.pop("carry_dropped", None)


def record_provisional(d: Any, e: dict[str, Any], provisional: Any, conflict: Any, now: float) -> None:
    """A row both sides changed on a host with no regen command: the tree's row kept, for the checks' ratchet to judge."""
    if provisional and not conflict:
        e["provisional"] = sorted(set(provisional))
        wlog(d, f"{e['id']}: {', '.join(e['provisional'])}: a row both sides changed and this host runs no regen "
                "command: kept the tree's row (main's), for the checks' ratchet to judge over the combined tree", now)
    else:
        e.pop("provisional", None)


def dropped_on_main(wt: Any, dropped: Any, base: Any, first: bool) -> Any:
    """The dropped (commit, via) pairs that main (base's history) carries: via is an ancestor of base, or the commit was
    an empty pick of the entry's first commit."""
    return [(c, v) for c, v in dropped if (is_ancestor(wt, v, base) if v else first)]


def drop_landed(st: Any, d: Any, e: dict[str, Any], on_main: Any, now: float) -> Any:
    """The entry without its commits main carries (`dropped` keeps them); ('landed', via) when nothing is left of it."""
    e["commits"] = left_after(e["commits"], on_main)
    e.setdefault("dropped", []).extend([[c, v] for c, v in on_main])
    ChangeRecords(st, d).save(e)
    wlog(d, dropped_line(e["id"], on_main, remote()), now)
    if not e["commits"]:
        return "landed", last_via(on_main)
    return None


def left_after(commits: list[str], dropped: list[tuple[str, str | None]]) -> list[str]:
    """The commits of an entry that are not among the dropped (commit, via) pairs."""
    gone = {c for c, _v in dropped}
    return [c for c in commits if c not in gone]


def dropped_line(entry_id: str, on_main: list[tuple[str, str | None]], remote_name: str) -> str:
    """The log line saying which commits of the entry main already carries, and how (via: the commit that carries it)."""
    return (f"{entry_id}: {len(on_main)} commit(s) already on {remote_name}/main, dropped: "
            + ", ".join(f"{c[:10]} (via {v[:10] if v else 'an empty pick'})" for c, v in on_main))


def last_via(dropped: list[tuple[str, str | None]]) -> str | None:
    """The commit that carries the last of the dropped ones that have one, or None when none does."""
    return next((v for _c, v in reversed(dropped) if v), None)


def apply_entry(st: ItemStore, d: str, wt: str, e: dict[str, Any], base: str, regen: bool = True,
                autoresolve: bool = False) -> tuple[str, Any]:
    """Pick the entry's commits onto wt's HEAD (base, or base plus earlier entries): ('ok', None), ('conflict', files),
    ('landed', via) or ('duplicate', via). A commit already on MAIN (base's history) is dropped from the entry for good
    (a partly landed entry keeps only the rest); one only an earlier entry carries is left out of this build alone (that
    entry may still be rejected). Nothing left of it on main: 'landed' -- the caller says LANDED, never pushes empty."""
    now = st.clock()
    first = git(wt, "rev-parse", "HEAD").strip() == base
    dropped, regenerated, provisional, resolved = [], [], [], [] if autoresolve else None
    skipped: list[Any] = []
    conflict = pick(wt, e["commits"], dropped, regen, regenerated, provisional, resolved, skipped)
    record_carry_dropped(d, e, skipped, conflict, now)
    record_autoresolved(d, e, resolved, conflict, now)
    record_regenerated(e, regenerated)
    record_provisional(d, e, provisional, conflict, now)
    if conflict:
        return "conflict", conflict
    if not dropped:
        return "ok", None
    return _after_drops(st, d, wt, e, base, first, dropped, now)


def _after_drops(st: ItemStore, d: str, wt: str, e: dict[str, Any], base: str, first: bool,
                 dropped: list[tuple[str, str | None]], now: float) -> tuple[str, Any]:
    """apply_entry's verdict when some commits were dropped: 'landed' (nothing left of it on main), 'duplicate' (all of
    it on an earlier entry), else 'ok' with the rest."""
    on_main = dropped_on_main(wt, dropped, base, first)
    landed = drop_landed(st, d, e, on_main, now) if on_main else None
    return landed or _duplicate_or_ok(e, dropped)


def _duplicate_or_ok(e: dict[str, Any], dropped: list[tuple[str, str | None]]) -> tuple[str, Any]:
    """'duplicate' when nothing of entry e is left once `dropped` are (all of it is on an earlier entry), else 'ok'."""
    if not left_after(e["commits"], dropped):
        return "duplicate", last_via(dropped)
    return "ok", None
