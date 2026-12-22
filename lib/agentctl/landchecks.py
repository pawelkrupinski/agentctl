# agentctl, part `landchecks`: `agentctl land`'s pre-push checks and claims
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git, remote
from agentctl.repos import precheck_hook
from agentctl.lander import commit_keys
from agentctl.redfixes import fixes_of
from agentctl.waiting import waiting_commits
from agentctl.govclass import gov_class_of
from agentctl.landdryrun import dry_run
from agentctl.ports import InboxSink, LeaseSet, RunsReader
from agentctl.machine import MachineProbe


MAIN_MOVED = "main moved"  # land_loop: the check outside the lock no longer covers origin/main


def classed_dry_run(repo: Any, hook: Any, head: Any, commits: list[str], reds: Any, log_path: Any, attempt: Any, clock: Any, store: Any,
                    mode: Any = "--range", *, a: Any, fix_replay_proofs: dict[Any, Any], leases: LeaseSet, machine: MachineProbe,
                    missing_row_said: set[str], never_green_at: dict[Any, Any], production: dict[str, bool],
                    retired: dict[Any, Any], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> Any:
    """land's dry run of what it will push (`commits`), admitted at the governor class they and the gate's `reds` give
    (govclass.gov_class_of): dry_run's None, or land's rc."""
    cls = gov_class_of(repo, commits, reds, tick_facts=tick_facts, runs=runs, production=production, inbox=inbox)
    return dry_run(repo, hook, head, log_path, attempt, clock, store, mode, cls=cls, a=a, fix_replay_proofs=fix_replay_proofs,
                   machine=machine, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired,
                   runs=runs, inbox=inbox, leases=leases)


def land_check_first(repo: str, main_ref: Any, log_path: Any, a: Any, clock: Any, store: Any, attempt: Any, head: str, reds: Any, *, tick_facts: dict[str, Any], production: dict[str, bool],
                     runs: RunsReader, machine: MachineProbe, fix_replay_proofs: dict[Any, Any], missing_row_said: set[str],
                     never_green_at: dict[Any, Any], retired: dict[Any, Any], inbox: InboxSink, leases: LeaseSet) -> Any:
    """None when the hook's check of what the push will carry passed (or none is needed); else land's exit code, MAIN_MOVED
    when main moved since the check outside the lock."""
    hook = precheck_hook(repo)
    prechecked = getattr(a, "prechecked", None)
    if hook and prechecked and prechecked != (head, git(repo, "rev-parse", main_ref).strip()):
        # main moved since the check outside the lock: give the lock back and check again outside it
        a.prechecked = None
        return MAIN_MOVED
    if hook and not prechecked:
        # CHECK FIRST: the hook's dry run over exactly what the push will carry (its pass is stored, so the push's own
        # hook run reuses it in seconds). A long hook inside `git push` holds the push's ssh connection idle, and a
        # tunnel drop kills it after "all clear" (2026-10-23); the area tests make long hooks the norm.
        return classed_dry_run(repo, hook, head, waiting_commits(repo, f"{remote()}/main", head), reds, log_path, attempt + 1,
                               clock, store, a=a, fix_replay_proofs=fix_replay_proofs, machine=machine,
                               missing_row_said=missing_row_said, never_green_at=never_green_at, production=production,
                               retired=retired, runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)
    return None


def land_claims(repo: str, a: Any, head: str, store: Any, *, runs: RunsReader, inbox: InboxSink) -> None:
    """What the push carries, noted on the args: the runs its commits claim to fix (the watch verifies them) and the
    lander's keys (lander.py), so the commits are found on main again."""
    try:
        a.fixes = sorted(fixes_of(repo, waiting_commits(repo, f"{remote()}/main", head), store, runs=runs, inbox=inbox))
    except Exception:
        a.fixes = []
    try:  # THE LANDER (lander.py): what this push carries, keyed so the commits are found on main again
        a.lander_keys = commit_keys(repo, f"{remote()}/main", head)
    except Exception:
        a.lander_keys = []
