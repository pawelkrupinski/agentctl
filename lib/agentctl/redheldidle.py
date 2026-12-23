# agentctl, part `redheldidle`: holders of a red: the idle ones released, the live claims and siblings renewed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import StaleVersion, is_terminal
from agentctl.timefmt import parse_time
from agentctl.redknobs import knob_red_held_idle, knob_red_join_idle
from agentctl.agewords import fmt_age
from agentctl.redrecord import lease_is_live, red_names, red_what
from agentctl.leases import LeaseKinds, lease_meta
from agentctl.red import RED_CLAIM_TTL, RED_FIXER_TTL
from agentctl.redcommits import red_commits_naming, red_fixes_red_commits
from agentctl.redclaimprogress import red_joined_progress, red_wt_mark
from agentctl.verdict import VerdictKind, verdict_kind
from agentctl.ports import InboxSink, RedStore


def progress_times(m: dict[str, Any], d: dict[str, Any]) -> list[float]:
    """The times red d, held under lease meta `m`, showed progress by its own record: the lease's `progressed_at` (0 when
    never) and every DIAGNOSED or LANDED outcome of its history that has a readable time."""
    at = [float(m.get("progressed_at") or 0)]
    for h in d.get("history") or []:
        if verdict_kind(h.get("outcome")) in (VerdictKind.DIAGNOSED, VerdictKind.LANDED) and h.get("at"):
            try:
                at.append(parse_time(h["at"]).timestamp())
            except (ValueError, TypeError):
                pass
    return at


def red_owned_progress_at(row: dict[str, Any], d: dict[str, Any]) -> float:
    """When red d, held by owned lease row, last showed progress of its own (0 when never)."""
    m = lease_meta(row)
    at = progress_times(m, d)
    at += [ct for _sha, ct in red_commits_naming(m.get("worktree"), red_names(d), ("Fixes-Red", "Diagnoses-Red"))[:1]]
    return max(at)


def stalled_why(row: dict[str, Any], d: dict[str, Any], t: float, since: float, idle: float) -> str | None:
    """The release outcome of red d, held by owned lease row, when it showed no progress since `since` for `idle`
    seconds by `t`; None while it is within its window."""
    if t - since < idle:
        return None
    return (f"STALLED: no progress on {red_what(d)} for {fmt_age(t - since)} in {row['holder']}'s hand (no DIAGNOSED "
            f"line, commit naming it or note on it within {fmt_age(idle)}): released, offered again")


def red_owned_idle(store: Any, row: dict[str, Any], t: float, *, inbox: InboxSink) -> str | None:
    """None while a red under an owner's lease shows progress of its own (RED_HELD_IDLE), else the release outcome."""
    it = _joined_item(store, row)
    if not is_leased(it):
        return None
    d = it["data"]
    since = max(float(row.get("acquired_at") or t), red_owned_progress_at(row, d))
    why = stalled_why(row, d, t, since, float(knob_red_held_idle()))
    if why:
        inbox.write("red", f"RED NO PROGRESS: {why}", [f"RED NO PROGRESS: {why}"], [], 1,
                    cwd=lease_meta(row).get("worktree"))
    return why


def is_leased(it: dict[str, Any] | None) -> bool:
    """Whether the red item exists and is under a fixer's or owner's lease."""
    return it is not None and it["state"] == "leased"


def red_holder_idle(store: Any, row: dict[str, Any], t: float, *, inbox: InboxSink) -> str | None:
    """The release outcome of a live red lease that shows no progress on its red (a joined one's, an owner-held
    one's), else None."""
    if LeaseKinds.is_joined(row):
        return red_joined_idle(store, row, t)
    return red_owned_idle(store, row, t, inbox=inbox) if LeaseKinds.is_owned(row) else None


def fix_progress(it: dict[str, Any] | None, d: dict[str, Any]) -> str | None:
    """What shows a joined red worked on by a fix: one pending or recorded on it, or the red already ended; else None."""
    if it and (it["state"] == "fix-pending" or is_terminal("red", it["state"]) or d.get("fix")):
        return f"fix {(d.get('fix') or {}).get('entry') or it['state']}"
    return None


def _joined_progress(it: Any, d: dict[str, Any], m: dict[str, Any]) -> str | None:
    """What shows a joined red worked on (a fix on it, or a commit naming it in the holder's worktree), else None."""
    fix = fix_progress(it, d)
    sha = red_fixes_red_commits(m.get("worktree"), red_names(d)) if it and not fix else None
    return fix or (f"commit {sha[:10]}" if sha else None)


def _joined_item(store: Any, row: dict[str, Any]) -> Any:
    """The red item a joined lease row names, or None."""
    return store.item("red", str(row.get("item") or "").split(":", 1)[-1]) if row.get("item") else None


def _release_joined(store: Any, it: Any, d: dict[str, Any], row: dict[str, Any]) -> bool:
    """Mark the joined red's holder as released from it; False when another writer moved the red (the next pass)."""
    try:
        store.update_item("red", it["id"], it["version"],
                          {"family_released": sorted(set(d.get("family_released") or []) | {row["holder"]})})
    except StaleVersion:
        return False
    return True


def red_joined_idle(store: RedStore, row: dict[str, Any], t: float) -> str | None:
    """None while a joined red is within its window or worked on (marked so), else the release outcome."""
    m = lease_meta(row)
    if not m.get("joined_at") or m.get("progressed"):
        return None
    it = _joined_item(store, row)
    d = (it or {}).get("data") or {}
    note = _joined_progress(it, d, m)
    if note:
        red_joined_progress(store, row, note)
        return None
    idle = knob_red_join_idle()
    if t - float(m["joined_at"]) < idle or (it and not _release_joined(store, it, d, row)):
        return None
    return (f"RELEASED: no progress on it {fmt_age(t - float(m['joined_at']))} after it joined {row['holder']}'s lease "
            f"(no commit, land or note for it within {fmt_age(idle)}): offered to a fixer of its own")


def _renew_target(store: Any, row: Any, m: Any, t: Any) -> Any:
    """(mark, ttl) a live claim or sibling row renews with, or None: another kind, or a sibling revoked here."""
    if LeaseKinds.is_claim(row):
        return red_wt_mark(m.get("worktree")), m.get("ttl") or RED_CLAIM_TTL
    if LeaseKinds.of(row) != LeaseKinds.SIBLING:
        return None
    prim = store.get(m.get("primary") or "")  # held by its run's fixer: lives exactly as long as that fixer's own lease
    if not lease_is_live(prim, t) or prim["holder"] != row["holder"]:
        store.revoke(row["name"], "its run's fixer ended")
        return None
    return f"with {prim['renewed_at']}", RED_FIXER_TTL


def red_renew_holders(store: Any, t: float, *, inbox: InboxSink) -> None:
    """Each live interactive claim renewed by its worktree's activity (no activity: it lapses at its TTL); each sibling
    exactly as long as its run's fixer's own lease; a joined red released when it shows no progress (red_joined_idle)."""
    for row in store.list("red/"):
        if not lease_is_live(row, t):
            continue
        m = lease_meta(row)
        why = red_holder_idle(store, row, t, inbox=inbox)
        if why:
            store.revoke(row["name"], why)
            continue
        target = _renew_target(store, row, m, t)
        if target and target[0]:
            store.renew(row["name"], row["epoch"], row["secret"], *target)
