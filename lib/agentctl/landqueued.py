# agentctl, part `landqueued`: `agentctl land`'s queue subcommand and the queued-land branch
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import argparse
from agentctl.queuerecheck import queue_mode
from agentctl.queuecommand import queue_command
from agentctl.queueenter import enqueue
from agentctl.landuntil import land_until_done
from agentctl.clock import Clock
from agentctl.ciruns import CiRuns
from agentctl.ports import InboxSink, RunsReader


LAND_SUBCOMMANDS = {"status": "status", "hold": "pause", "release": "resume", "cancel": "cancel"}


def land_queue_subcommand(a: Any, store: Any, *, clock: Clock, missing_row_said: set[str], runs: RunsReader) -> Any:
    """`land status | hold | release | cancel <id>`: the queue (design §14.5)."""
    if a.lcmd == "cancel" and not a.entry:
        print("usage: agentctl land cancel <id>")
        return 2
    w = argparse.Namespace(wcmd=LAND_SUBCOMMANDS[a.lcmd], repo=a.repo, entry=a.entry,
                           hold_for=getattr(a, "hold_for", None), hold_why=getattr(a, "hold_why", None),
                           owner=getattr(a, "owner", False))
    return queue_command(w, store, clock=clock, missing_row_said=missing_row_said, runs=runs)


def land_queued(repo: str, main_ref: Any, sh: Any, a: Any, clock: Any, store: Any, *, fix_replay_proofs: dict[Any, Any], missing_row_said: set[str], runs: CiRuns, inbox: InboxSink) -> Any:
    """land's exit code when the land queue takes the change (--until-done: submit, wait, clean up; else rebase, guard,
    QUEUED -- the checks and the push are the processor's); None when it lands directly."""

    def enqueue_change() -> Any:
        return enqueue(repo, main_ref, sh, a, clock, store, fix_replay_proofs=fix_replay_proofs, missing_row_said=missing_row_said,
                       runs=runs, inbox=inbox)
    if getattr(a, "until_done", False):  # the whole tail: submit, wait, clean up (queueuntil.py LAND --UNTIL-DONE)
        if not queue_mode(repo, a):
            print("NOT LANDED: --until-done is the land queue's (movies); it takes no --follow / --no-watch")
            return 1
        return land_until_done(repo, main_ref, a, clock, store, enqueue_change)
    if queue_mode(repo, a):  # THE LAND QUEUE: rebase, guard, QUEUED -- the checks and the push are the processor's
        return enqueue_change()
    return None


def land_on_branch(branch: str, dirty: Any, sh: Any) -> bool:
    """True when the worktree is on `branch` (switched there if need be); else NOT LANDED is printed and it is False."""
    r = sh("git", "rev-parse", "--abbrev-ref", "HEAD")
    if r.stdout.strip() == branch:
        return True
    if dirty:
        print("NOT LANDED: --branch with a dirty tree; commit first")
        return False
    r = sh("git", "switch", branch)
    if r.returncode:
        print(f"NOT LANDED: cannot switch to {branch}: {r.stderr.strip()}")
        return False
    return True
