# agentctl, part `landerindex`: the lander's records read back: every recorded landing, indexed to find the lander of a commit on main, and the commits a landed change is noted with
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from contextlib import suppress
from typing import Any
from agentctl.statemachines import StaleVersion
from agentctl.queueknobs import knob_lander_landed_every
from agentctl.core import git_ok, print_error, remote
from agentctl.repos import RED_PRIMARY
from agentctl.ports import ItemStore
from agentctl.itemfind import find_items, open_or_recent
from agentctl.lander import LANDER_KEEP, commit_key, commit_keys


LANDING_KEYS = ("lander", "commit_keys", "change", "landed_commits", "worktree", "branch", "repo")  # what _landing_row reads of an item's data


def _record_items(store: Any, typ: str) -> Any:
    """The store's items of a type still open or kept within LANDER_KEEP (the records the index serves), none when it
    cannot be read (said, never fatal)."""
    try:
        return open_or_recent(store, typ, store.clock() - LANDER_KEEP, LANDING_KEYS)
    except (Exception, SystemExit) as e:
        print_error(f"blame: could not read the {typ} items ({str(e)[:120]})")
        return []


def _landing_repo(d: dict[str, Any], lander: Any) -> str:
    return (lander or {}).get("repo") or d.get("repo") or RED_PRIMARY


def _landing_row(it: Any, typ: str, o_r: str | None) -> dict[str, Any] | None:
    """The landing an item records, or None: it records none, or it is another repo's than o_r."""
    d = it["data"] or {}
    lander = d.get("lander")
    keys = d.get("commit_keys")
    if not keys and not lander:
        return None
    if o_r and _landing_repo(d, lander) != o_r:
        return None
    return {"change": d.get("change") or it["id"], "lander": lander, "commit_keys": keys or [],
            "landed_commits": d.get("landed_commits") or {}, "state": it["state"], "type": typ,
            "worktree": d.get("worktree"), "branch": d.get("branch")}


def lander_records(store: ItemStore, o_r: str | None = None) -> list[dict[str, Any]]:
    """[{change, lander, commit_keys, landed_commits, state}]: every recorded landing of the last LANDER_KEEP s -- the
    change items (queued landings) and the lander items (direct ones) -- for repo o_r (None: all)."""
    return [row for typ in ("change", "lander") for it in _record_items(store, typ) if (row := _landing_row(it, typ, o_r))]


def _record_index_keys(rec: Any) -> Any:
    """The index keys one lander record answers to (see lander_index)."""
    keys: list[tuple[str, ...]] = [("sha", sha) for sha in rec.get("landed_commits") or {}]
    for k in rec.get("commit_keys") or []:
        if k.get("sha"):
            keys.append(("sha", k["sha"]))
        if k.get("patch_id"):
            keys.append(("pid", k["patch_id"]))
        if k.get("subject") and k.get("at"):
            keys.append(("subj", k["subject"], k["at"]))
    return keys


def lander_index(records: list[dict[str, Any]]) -> dict[tuple[Any, ...], dict[str, Any]]:
    """{key: record} by main sha, sha, patch-id and (subject, author time); a landed change outranks any other."""
    idx: dict[tuple[Any, ...], dict[str, Any]] = {}
    for rec in sorted(records, key=lambda r: r["state"] == "landed"):  # landed last: it wins
        idx.update(dict.fromkeys(_record_index_keys(rec), rec))
    return idx


def lander_of_commit(idx: dict[tuple[Any, ...], dict[str, Any]], key: dict[str, Any]) -> dict[str, Any] | None:
    """The record that landed main commit `key` ({sha, patch_id, subject, at}), or None."""
    for k in (("sha", key.get("sha")), ("pid", key.get("patch_id")), ("subj", key.get("subject"), key.get("at"))):
        if None not in k and k in idx:
            return idx[k]
    return None


def main_commit_lander(store: Any, repo: str, sha: str) -> Any:
    """The lander (its session, agent, worktree, claude pid) of the landing that brought main commit sha of `repo` in,
    None when no record names it (the owner's own commit, or older than the records)."""
    rec = lander_of_commit(lander_index(lander_records(store, RED_PRIMARY)), commit_key(repo, sha))
    return (rec or {}).get("lander")


def _landed_unnoted(it: Any, t: Any) -> Any:
    """Whether a change item landed in the last day with commit keys and no `landed_commits` noted yet."""
    return bool(it["state"] == "landed" and (it["data"] or {}).get("commit_keys")
                and not it["data"].get("landed_commits") and t - float(it["entered_at"]) < 86400)


def _note_landed_commits(store: Any, it: Any, keys: Any) -> Any:
    """Note on landed change item `it` its commits on main (sha -> patch-id), found by the keys it recorded at
    submission; the line to report, or None when none is found (or the item moved meanwhile)."""
    idx = lander_index([{"change": it["id"], "commit_keys": it["data"]["commit_keys"], "state": "landed"}])
    hits = {k["sha"]: k.get("patch_id") for k in keys if lander_of_commit(idx, k)}
    if not hits:
        return None
    with suppress(StaleVersion):
        store.update_item("change", it["id"], it["version"], {"landed_commits": hits})
        return f"lander: {it['id']} landed as {', '.join(s[:9] for s in hits)}"
    return None


def lander_note_landed(store: ItemStore, repo: str, o_r: str, t: float, landed_at: dict[str, float],
                       force: bool = False) -> list[str]:
    """Every LANDER_LANDED_EVERY s: each change landed in the last day whose commits on main are not noted yet gets them
    (`landed_commits`: main sha -> patch-id), found by the keys it recorded at submission. Returns what it noted.
    `landed_at`: the caller's memo, repo -> when it last noted."""
    if not force and t - landed_at.get(repo, 0) < knob_lander_landed_every():
        return []
    landed_at[repo] = t
    todo = [it for it in find_items(store, "change", ["landed"], since=t - 86400) if _landed_unnoted(it, t)]
    if not todo or not repo:
        return []
    main = f"{remote()}/main"
    base = f"{main}~200" if git_ok(repo, "rev-parse", "-q", "--verify", f"{main}~200") else None
    keys = commit_keys(repo, base, main)
    return [line for it in todo if (line := _note_landed_commits(store, it, keys))]
