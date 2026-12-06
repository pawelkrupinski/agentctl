# agentctl, part `checkbase`: a check round's main and commits: origin/main fetched, the change's commits here, the run an earlier checker left adopted
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git, remote
from agentctl.clones import fetch_main, note_clone_suspect
from agentctl.queueinfra import FETCH_MAIN_FAILED, requeue_infra
from agentctl.gitrepo import commit_known, is_ancestor
from agentctl.ports import CloneHold, InboxSink, TimeSource


def fetched_main(st: Any, repo: str, d: str, e: dict[str, Any], clock: TimeSource, *, inbox: InboxSink, holding: CloneHold) -> str | None:
    """origin/main's sha after a fetch; None when it failed (the change requeued: never checked on a stale main).
    `holding`: the check round's hold of the clone, passed on to the re-queue's clone probe."""
    fetched, ferr = fetch_main(repo)  # a corruption signature marks the clone for repair (clone_heal_tick)
    if fetched:
        return git(repo, "rev-parse", f"{remote()}/main").strip()
    last = (ferr.strip().splitlines() or ["?"])[-1][:240]  # git's own words say why (2026-10-29: "Could not read 409b8bb...")
    requeue_infra(st, d, e, f"{FETCH_MAIN_FAILED}: {last}", clock.time(), reason=FETCH_MAIN_FAILED, detail=ferr,
                  repo=repo, inbox=inbox, holding=holding)
    return None


def commits_here(st: Any, repo: str, d: str, e: dict[str, Any], clock: TimeSource, *, inbox: InboxSink) -> bool:
    """The change's commits are in the clone (phase 2: on the remote as land/<id>, fetched here); else it is requeued."""
    if commit_known(repo, e['head']):
        return True
    lr = git(repo, "fetch", "--quiet", remote(), f"refs/heads/land/{e['id']}", check=False)
    if commit_known(repo, e['head']):
        return True
    lerr = (lr.stderr or "").strip()
    note_clone_suspect(repo, lerr)
    requeue_infra(st, d, e, f"its commits are not here and refs/heads/land/{e['id']} gave none"
                  + (f": {lerr.splitlines()[-1][:240]}" if lerr else ""), clock.time(), detail=lerr, repo=repo, inbox=inbox)
    return False


def adopted_run(repo: str, e: dict[str, Any], rem: dict[str, Any], base: str) -> bool:
    """ON ITS OWN BASE (2026-11-15 22:42Z: the reconciler's restart on a new pin killed its detached checkers; their
    replacements, after main had moved, cancelled one half-done run and threw a green one away -- this adoption once
    demanded the CURRENT main, from before the push learned to judge a moved main, e6a5b93). The run is adopted on
    the base it checked, while main still holds that base; the push then judges what landed since, exactly as for a
    checker that had survived: re-checked when it overlaps, pushed without re-check when it does not. A replacement
    checker (the last one lost its lease, died or re-exec'd mid-wait) goes on with the same tip, its run."""
    return bool(rem.get("head") == e["head"] and rem.get("base") and not rem.get("collected_at")
                and rem.get("status") not in ("cancelled", "skipped", "abandoned")
                and commit_known(repo, rem.get('tip'))
                and is_ancestor(repo, rem["base"], base))


def round_base(st: Any, repo: str, d: str, e: dict[str, Any], clock: TimeSource, *, inbox: InboxSink, holding: CloneHold) -> str | None:
    """The main the round checks on, with the change's commits here; None when either failed (the change requeued)."""
    base = fetched_main(st, repo, d, e, clock, inbox=inbox, holding=holding)
    return base if base is not None and commits_here(st, repo, d, e, clock, inbox=inbox) else None
