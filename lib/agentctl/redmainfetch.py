# agentctl, part `redmainfetch`: keeping the red tick's clone of main current: fetch main when the snapshot's runs name a head it lacks
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import Snapshot
from agentctl.core import git_ok, print_error, remote
from agentctl.gitrepo import commit_known
from agentctl.clones import RED_MAIN_REFETCH, fetch_main


def _snapshot_heads(snap: Any) -> Any:
    """The head shas of the snapshot's gate runs (the newest three each) and of its latest runs."""
    heads = {r.get("headSha") for g in snap.get("gate") or [] for r in (g.get("runs") or [])[:3]}
    return heads | {v.get("headSha") for v in (snap.get("latest") or {}).values() if isinstance(v, dict)}


def _missing_heads(repo: Any, snap: Any) -> Any:
    """The head commits of the snapshot's main runs that the clone lacks."""
    heads = _snapshot_heads(snap)
    return frozenset(h for h in heads if h and not commit_known(repo, h))


def red_main_current(repo: str | None, snap: Snapshot | None, main_fetched: dict[Any, Any], clock: Any) -> bool:
    """Fetch main into repo when the snapshot's main runs name a head commit it lacks. Returns True when it fetched. `main_fetched`: the caller's memo of
    when it last fetched for the same missing heads."""
    if not repo or not snap or not git_ok(repo, "rev-parse", "--verify", "-q", f"refs/remotes/{remote()}/main"):
        return False  # no clone, or one that never fetched main (nothing of main's to keep up to date)
    missing = _missing_heads(repo, snap)
    if not missing:
        return False
    at = main_fetched.get((repo, missing))
    if at and clock.time() - at < RED_MAIN_REFETCH:  # a head main never had (a run of a commit since gone): not every tick
        return False
    main_fetched.clear()
    main_fetched[(repo, missing)] = clock.time()
    ok, why = fetch_main(repo)
    if not ok:
        print_error(f"red tick: main moved past the clone and could not be fetched ({why[-160:]}): fixes read from the old main")
    return True
