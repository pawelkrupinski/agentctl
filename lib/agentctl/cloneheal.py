# agentctl, part `cloneheal`: keeping the server clone healthy: ensured and verified, probed, repaired in place and healed on the tick
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import threading
from collections.abc import Iterable
from typing import Any
from agentctl.answer import Answer, CannotTell
from agentctl.conditionregistry import ConditionRegistry
from agentctl.storeknobs import knob_clone_lock_wait, knob_clone_repair_retry, knob_movies_remote
from agentctl.core import git, git_ok, print_error, remote
from agentctl.repos import server_repo
from agentctl.clones import CORRUPT_GIT, clone_exclusive, clone_shared, clone_side, heal_enabled
from agentctl.conditions import ProbeResult, open_condition, recovery_recheck, run_probe
from agentctl.serverclone import clean_clone_tmps, clone_into_temp, clone_verify, server_clone_remote
from agentctl.statefile import read_record
from agentctl.ports import CloneHold, InboxSink, ItemStore
from agentctl.clonefiles import (
    broken_copies, broken_path, clear_suspect, has_git_dir, make_room, move_path, read_worktree_admin, remove_tree, worktree_admins,
    write_worktree_admin)


def _clone_server_repo(repo: str, now: float) -> None:
    """Make the server's clone at repo from $AGENTCTL_MOVIES_REMOTE, whatever is there kept aside."""
    url = knob_movies_remote()
    if not url:
        raise SystemExit(f"agentctl tick: no clone at {repo} and no $AGENTCTL_MOVIES_REMOTE to clone it from")
    tmp = clone_into_temp(repo, url, now)
    make_room(repo, broken_path(repo, now))  # something that is no clone: kept aside, never overwritten
    move_path(tmp, repo)


def _verify_server_clone(repo: str, store: Any, registry: ConditionRegistry, ran_at: dict[str, float], *, inbox: InboxSink) -> None:
    server_clone_remote(repo)
    if heal_enabled(repo):  # at startup: a clone that does not verify is repaired before the first tick
        _repair_unverified(repo, store, registry, ran_at, inbox=inbox)


def _repair_unverified(repo: str, store: ItemStore, registry: ConditionRegistry, ran_at: dict[str, float], *, inbox: InboxSink) -> None:
    """Repair the clone when it does not verify."""
    ok, detail = clone_verify(repo)
    if not ok:
        repair_clone(repo, f"at startup the clone did not verify: {detail}", store, registry, ran_at, inbox=inbox)


def _server_clone_path(given: str | None) -> str:
    """The clone path given, else the server's own."""
    return given or server_repo()


def ensure_server_clone(given: str | None, store: Any, registry: ConditionRegistry, ran_at: dict[str, float], *, inbox: InboxSink) -> str:
    repo = _server_clone_path(given)
    clean_clone_tmps(repo)
    if has_git_dir(repo):
        _verify_server_clone(repo, store, registry, ran_at, inbox=inbox)
    else:
        _clone_server_repo(repo, store.clock())
    return repo


_clone_repairing = threading.Lock()


def probe_clone_health(a: dict[str, Any], holding: CloneHold = CloneHold.NOT_HELD) -> tuple[bool, str]:
    """The clone verifies and a fetch of main works. A fetch failing without a corruption signature (the network,
    GitHub) cannot tell (CannotTell). `holding`: HELD when the caller holds the clone shared already (a check round's
    re-queue opening this condition), never stored with the condition: its re-runs take the clone themselves."""
    repo = a.get("repo") or server_repo()
    with clone_shared(repo, holding):
        if not has_git_dir(repo):
            return False, f"no clone at {repo}"
        ok, detail = clone_verify(repo)
        if not ok:
            return False, detail
        r = git(repo, "fetch", "--quiet", remote(), "main", check=False)
        corrupt = fetch_corruption(r.returncode, r.stderr, remote())
        if corrupt:
            return False, corrupt
        ok, detail = clone_verify(repo)
        return ok, ("fetched and verified: " if ok else "") + detail


def fetch_corruption(returncode: int, stderr: str | None, remote_name: str) -> str | None:
    """What a failed fetch says when it carries a corruption signature (the clone is broken), None for a fetch that worked;
    CannotTell for one failing otherwise (the network, GitHub)."""
    err_ = (stderr or "").strip()
    if returncode == 0:
        return None
    if CORRUPT_GIT.search(err_):
        return f"git fetch {remote_name} main: {err_[-240:]}"
    raise CannotTell(f"git fetch {remote_name} main: {err_[-240:]}")


def _relink_worktree(repo: Any, old: Any, name: Any, main_sha: Any) -> Any:
    """One of the broken clone's worktrees (admin dir `old`) as a worktree of the new clone; its path, None when unreadable."""
    admin = read_worktree_admin(old)
    if admin is None or not admin.linked:
        return None
    tree = os.path.dirname(admin.gitfile)
    new = os.path.join(repo, ".git", "worktrees", name)
    ref = admin.head[5:].strip() if admin.head.startswith("ref: ") else None
    write_worktree_admin(new, admin.gitfile, f"ref: {ref}" if ref and git_ok(repo, "rev-parse", "--verify", "-q", ref) else main_sha)
    git(tree, "reset", "-q", check=False)  # the index from the new HEAD; the tree's files (its build) stay
    return tree


def without_main(branches: list[str]) -> list[str]:
    """The branches but `main` (the new clone has its own)."""
    return [b for b in branches if b != "main"]


def relink_worktrees(repo: str, broken: str) -> list[str]:
    """The broken clone's worktrees (the check and waiting trees) as worktrees of the new clone: their admin dirs made
    anew (the same paths: the clone's path did not change), HEAD on their branch when the new clone has it (carried
    over from the broken copy where readable), else detached at main, and their index rebuilt. Returns their paths."""
    main_sha = git(repo, "rev-parse", f"{remote()}/main").strip()
    branches = git(broken, "for-each-ref", "--format=%(refname:short)", "refs/heads/", check=False).stdout.split()
    for b in without_main(branches):
        git(repo, "fetch", "--quiet", "--no-tags", broken, f"+refs/heads/{b}:refs/heads/{b}", check=False)
    trees = [_relink_worktree(repo, old, name, main_sha) for old, name in worktree_admins(broken)]
    return [t for t in trees if t]


def relinked_or_none(repo: str, broken: str) -> list[str]:
    """relink_worktrees, whose failure is said and no reason to stop the repair (check_tree makes the trees again)."""
    try:
        return relink_worktrees(repo, broken)
    except (Exception, SystemExit) as e:
        print_error(f"clone repair: re-linking the worktrees failed ({str(e)[:160]}); check_tree makes them again")
        return []


def repaired_line(repo: str, broken: str, trees: list[str], gone: list[str]) -> str:
    """What a repair did: the broken copy kept aside, the worktrees re-linked, the older broken copies removed."""
    return (f"clone repair: {repo} re-cloned and swapped in; the broken copy is {broken}"
            + (f"; {len(trees)} worktree(s) re-linked" if trees else "")
            + (f"; removed {', '.join(os.path.basename(g) for g in gone)}" if gone else ""))


def prune_broken(repo: str, keep: str) -> list[str]:
    """Every <repo>.broken-* but keep (at most one broken copy is kept)."""
    gone = []
    for p in broken_copies(repo):
        if os.path.realpath(p) != os.path.realpath(keep):
            remove_tree(p)
            gone.append(p)
    return gone


def clone_condition(repo: str, text: str, probe: ProbeResult, store: ItemStore, tail: Iterable[str] = (), *, inbox: InboxSink) -> dict[str, Any] | None:
    return open_condition("CLONE", text, probe, [], key=f"clone-{os.path.basename(os.path.abspath(repo))}",
                          command="tick", tail=list(tail), store=store, inbox=inbox)


def repair_clone(repo: str, why: str, store: ItemStore, registry: ConditionRegistry, ran_at: dict[str, float], *,
                 inbox: InboxSink) -> str | None:
    """Clone afresh into a temp directory, swap it in under the clone lock, keep the broken copy (one only), re-link the
    worktrees. Opens the CLONE condition (with git's error) first; its probe, passing after the swap, closes it.
    Returns what it did, or None when another repair runs or the users never let go (tried again next tick)."""
    if not _clone_repairing.acquire(blocking=False):
        return None
    try:
        now = store.clock()
        ran_at[f"clone repair {os.path.realpath(repo)}"] = now  # the process's throttles (Caches.ran_at)
        url = knob_movies_remote()
        if not url:
            raise SystemExit(f"agentctl: cannot repair {repo}: no $AGENTCTL_MOVIES_REMOTE")
        try:
            clone_condition(repo, f"CLONE BROKEN: {repo}: {why.splitlines()[0][:300]}; re-cloning it from {url}",
                            run_probe(probe_clone_health, {"repo": repo}), store, tail=why.splitlines()[-15:], inbox=inbox)
        except (Exception, SystemExit) as e:
            print_error(f"clone repair: the CLONE condition could not be opened ({str(e)[:160]})")
        print_error(f"clone repair: {repo} is broken ({why.splitlines()[0][:200]}): cloning {url} afresh")
        tmp = clone_into_temp(repo, url, now)
        broken = broken_path(repo, now)
        with clone_exclusive(repo) as held:
            if not held:
                remove_tree(tmp)
                print_error(f"clone repair: {repo} stayed in use for "
                    f"{knob_clone_lock_wait():.0f} s; tried again next tick")
                ran_at.pop(f"clone repair {os.path.realpath(repo)}", None)
                return None
            move_path(repo, broken)
            move_path(tmp, repo)
            trees = relinked_or_none(repo, broken)
        gone = prune_broken(repo, broken)
        clear_suspect(repo)
        line = repaired_line(repo, broken, trees, gone)
        print_error(line)
        recovery_recheck("clone_health", store, registry, inbox=inbox)
        return line
    finally:
        _clone_repairing.release()


def clone_heal_tick(repo: str, store: ItemStore, registry: ConditionRegistry, ran_at: dict[str, float], *,
                    inbox: InboxSink) -> str | None:
    """The processor's "clone health" step: a suspect clone (a fetch failed with a corruption signature) is probed;
    broken, it is repaired (at most every CLONE_REPAIR_RETRY); healthy, the mark goes (it was something else)."""
    sus = read_record(clone_side(repo, "suspect.json"))
    if not sus:
        return None
    if store.clock() - ran_at.get(f"clone repair {os.path.realpath(repo)}", 0) < knob_clone_repair_retry():
        return None
    r = run_probe(probe_clone_health, {"repo": repo})
    if r.ok is Answer.YES:
        clear_suspect(repo)
        return f"clone health: {repo} is fine ({r.detail})"
    if r.ok is Answer.UNKNOWN:
        return None  # cannot tell now (the network): looked at again next tick
    return repair_clone(repo, f"{r.detail}\n{sus.get('error') or ''}".strip(), store, registry, ran_at, inbox=inbox)


def clone_health_lines(repo: str, store: Any, registry: ConditionRegistry, ran_at: dict[str, float], *, inbox: InboxSink) -> list[str]:
    """The clone-health step's line (its heal tick's), none when healing is off for the repo or the tick had nothing to say."""
    line = clone_heal_tick(repo, store, registry, ran_at, inbox=inbox) if heal_enabled(repo) else None
    return [line] if line else []
