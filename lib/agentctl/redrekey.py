# agentctl, part `redrekey`: a red that changed its key: the two reds merged into one, its fields unioned
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import is_terminal
from agentctl.runsigs import classifier_version
from agentctl.redrecord import red_stored, red_what
from agentctl.red import red_close
from agentctl.ports import InboxSink, Item, Observation, RedStore


RED_DERIVED_FIELDS = ("holder", "fix", "block", "cause", "until", "tier", "priority")  # the tick's to set, from the state


def red_import_merge(into: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """One red's data from two spells of it: `other`'s history kept (fix, refuted, attempts, author, ...), the runs and
    jobs united, the newer last run and the earlier opening -- the red's NAMES are what links a Fixes-Red change to it."""
    by_id = lambda r: int((r or {}).get("databaseId") or 0)
    m = {**into, **{k: v for k, v in other.items() if v not in (None, [], {}, "") and not into.get(k)
                    and k not in RED_DERIVED_FIELDS}}
    m["last_run"] = max((into.get("last_run"), other.get("last_run")), key=by_id) or into.get("last_run")
    return {**m, **red_import_history(into, other), **red_import_unions(into, other)}


def red_import_unions(into: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """The runs and jobs of both spells of a red, united."""
    return {"runs": sorted(set(map(str, into.get("runs") or [])) | set(map(str, other.get("runs") or []))),
            "jobs": sorted(set(into.get("jobs") or []) | set(other.get("jobs") or []))}


def red_import_opening(into: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """{opened_at, opened_run} of the earlier spell to open; {} when neither says when."""
    opened = [x for x in (into, other) if x.get("opened_at")]
    if not opened:
        return {}
    first = min(opened, key=lambda x: float(x["opened_at"]))
    return {"opened_at": float(first["opened_at"]), "opened_run": first.get("opened_run")}


def red_import_history(into: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """The merged red's opening (the earlier, and the run that opened it), attempts (the most) and history (`other`'s first, then `into`'s own)."""
    theirs = other.get("history") or []
    return {**red_import_opening(into, other),
            "attempts": max(int(into.get("attempts") or 0), int(other.get("attempts") or 0)),
            "history": theirs + [h for h in into.get("history") or [] if h not in theirs]}


def red_merge_rekeyed(store: RedStore, active: dict[str, Item], obs: dict[str, Observation], *, inbox: InboxSink) -> list[str]:
    """Reds keyed apart that the classifier now reads as ONE failure: an open red keyed by an OLDER classifier (its
    `classifier`, recorded when it was opened or last observed) whose key is not observed any more,
    while a run of its own now fails the same job under another open red's key (the streak's signatures read again by
    this classifier), is merged into that red -- its runs (the names a `Fixes-Red:` change links by), history, refuted
    fixes and attempts kept -- and closed as re-keyed. Verify scrape recording #2406 (a WARN line), #2481 (a
    FileNotFoundException) and #2493 (the GermanyConvergenceSpec annotation) were one failure as three reds, and the
    fix waiting under `Fixes-Red: 2406` never held #2493's. Returns what it did; `active` is updated in place."""
    acts: list[str] = []
    cv = classifier_version()
    for key, it in list(active.items()) if obs else ():
        d = it["data"]
        if key in obs or is_terminal("red", it["state"]) or d.get("red_kind") in ("local", "stuck-run", "predicts") \
                or d.get("classifier") == cv:
            continue  # keyed by THIS classifier: a re-read of its run under other keys clears nothing (cf. red_gone)
        into = rekey_target(active, obs, key, d)
        if into:
            acts.append(merge_rekeyed(store, active, key, it, into, inbox=inbox))
    return acts


def red_seen_job_names(d: dict[str, Any]) -> set[str]:
    """The names of the jobs a red's data holds (those seen, else its jobs, else its one job), `?` aside."""
    return {str(j) for j in d.get("jobs_seen") or d.get("jobs") or [d.get("job")] if j and j != "?"}


def shares_run_and_job(o: dict[str, Any], runs: set[str], jobs: set[str]) -> bool:
    """Does observation o name one of the run names `runs` and hold one of the job names `jobs`?"""
    return bool(runs & set(map(str, o.get("names") or ())) and jobs & set(o.get("jobs") or ()))


def rekey_target(active: dict[str, Item], obs: dict[str, Observation], key: str, d: dict[str, Any]) -> Observation | None:
    """The observation of another open red of the workflow that red `key` (data d) is now the same failure as -- one of
    its own runs' names, and one of its jobs, among that red's -- or None."""
    runs = set(map(str, d.get("runs") or []))
    jobs = red_seen_job_names(d)
    into = [o for o in obs.values() if o["key"] != key and o["key"] in active and o["workflow"] == d.get("workflow")]
    return next((o for o in into if shares_run_and_job(o, runs, jobs)), None)


def merge_rekeyed(store: RedStore, active: dict[str, Item], key: str, it: Item, into: Observation, *, inbox: InboxSink) -> str:
    """Merge red `key` (item it) into the open red of observation `into`, close it as re-keyed, update `active`; the
    line saying so."""
    d = it["data"]
    runs = set(map(str, d.get("runs") or []))
    target = red_stored(store, active[into["key"]]["id"])
    td = target["data"]
    merged = red_import_merge(td, d)
    merged["refuted"] = sorted(set(td.get("refuted") or []) | set(d.get("refuted") or []))
    merged["merged_from"] = sorted(set(td.get("merged_from") or []) | {key})
    store.update_item("red", target["id"], target["version"],
                      {k: v for k, v in merged.items() if k not in RED_DERIVED_FIELDS and k != "key"})
    active[td["key"]] = red_stored(store, target["id"])
    red_close(store, red_stored(store, it["id"]), "cleared",
              f"re-keyed: the same failure as red {td['key']} ({red_what(td)}), merged into it with its runs "
              f"{', '.join(sorted(runs))}", inbox=inbox)
    active.pop(key, None)
    return f"merged red {key} ({red_what(d)}) into {td['key']}: one failure, re-keyed"
