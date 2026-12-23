# agentctl, part `localrecheck`: main's local checks run again: their lock, the recheck and its record of what failed and passed, the leftovers released
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git, print_error, remote
from agentctl.repos import precheck_hook
from agentctl.redunits import local_red, local_stale
from agentctl.localleftovers import local_cleared, release_local_leftovers
from agentctl.localrecord import apply_local_recheck
from agentctl.locallock import recheck_lock
from agentctl.localrun import recheck_base, recheck_in_tree
from agentctl.localtree import add_recheck_tree
from agentctl.ports import InboxSink, LeaseSet, GovernedMachine, TimeSource


# A STALE LOCAL RED (2026-10-27: `Local checks: RED on plain origin/main ac65cbbd7e` outlived the commit that fixed it).
# reds/local.json is keyed to the main sha it was computed on. Once origin/main moves past it the record is stale: shown as
# `stale, rechecking` (never RED), and the failing checks are run again on the new main's tree -- in the background by the
# processor's patrol (the governor's check class), synchronously by `red patrol`, or by the next land's dry run. A pass
# clears the red, releases its claims, stops its dispatched fixer (process groups) and puts FIX OK in the inbox; the
# fixer's worktrees whose commits are patch-equivalent on main are removed, any other is listed in the inbox.
def recheck_local(repo: str, wait: bool = True, *, machine: GovernedMachine, threads: dict[str, Any], inbox: InboxSink, leases: LeaseSet, clock: TimeSource) -> list[str]:
    """Recompute a stale local red on the current origin/main. Returns action lines (when it ran synchronously).
    threads: the process's bounded threads (Caches.bounded), where a background recheck still at work is found."""
    main = local_stale(repo)
    if not main:
        return release_local_leftovers(repo, clock.time(), inbox=inbox)
    if not wait:
        import threading
        t = threads.get("local-recheck")
        if t and t.is_alive():
            return []
        t = threading.Thread(target=lambda: _recheck_guarded(repo, main, machine, inbox=inbox, leases=leases, clock=clock), name="local-recheck", daemon=True)
        threads["local-recheck"] = t
        t.start()
        return []
    return _recheck_guarded(repo, main, machine, inbox=inbox, leases=leases, clock=clock)


def _recheck_guarded(repo: str, main: str, machine: GovernedMachine, *, inbox: InboxSink, leases: LeaseSet, clock: TimeSource) -> list[str]:
    """One recheck at a time across processes (the processor's and a `red patrol`): the second one leaves it."""
    try:
        lock = recheck_lock()
        if not lock.try_acquire():
            return []
        try:
            return run_local_recheck(repo, main, machine, inbox=inbox, leases=leases, clock=clock)
        finally:
            lock.release()
    except (Exception, SystemExit) as e:
        print_error(f"local recheck: skipped ({str(e).replace('agentctl: ', '')[:200]})")
        return []


def run_local_recheck(repo: str, main: str, machine: GovernedMachine, *, inbox: InboxSink, leases: LeaseSet, clock: TimeSource) -> list[str]:
    """Run the recorded failing checks on main's tree (the hook over <recorded main>..main, every other check skipped)."""
    failing = sorted(local_red().get("checks") or {})
    hook = precheck_hook(repo)
    if not hook:
        return []
    base = recheck_base(repo)
    synth = git(repo, "commit-tree", f"{main}^{{tree}}", "-p", base, "-m", f"agentctl recheck: {remote()}/main {main[:10]}").strip()
    tree = add_recheck_tree(repo, synth)
    if not tree:
        return []
    try:
        rc, out = recheck_in_tree(repo, main, hook, tree, base, synth, failing, machine, inbox=inbox, leases=leases, clock=clock)
    finally:
        git(repo, "worktree", "remove", "--force", tree, check=False)
        git(repo, "gc", "--auto", "--quiet", check=False)
    if rc is None:
        return []  # stalled: stays stale, rechecked next time
    now = clock.time()
    return apply_local_recheck(main, rc, out, lambda: local_cleared(repo, main, now, inbox=inbox), now)


