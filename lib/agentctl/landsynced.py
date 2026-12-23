# agentctl, part `landsynced`: `agentctl land`'s synced step
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import remote
from agentctl.repos import waiting_supported
from agentctl.waiting import must_wait, waiting_commits
from agentctl.landjoin import join
from agentctl.landsync import sync
from agentctl.redgatereds import gate_reds
from agentctl.ports import InboxSink, LeaseSet, RunsReader
from agentctl.redfixes import fixes_of


def land_synced(repo: str, main_ref: Any, sh: Any, a: Any, clock: Any, store: Any, log_path: Any, *, fix_replay_proofs: dict[Any, Any], missing_row_said: set[str], production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> tuple[Any, str | None, set[str]]:
    """(land's exit code or None, the head synced onto main, the gate's reds): the sync's NOT LANDED, or the change joined
    to `waiting` while main is red, decide here; else the push goes on."""
    leases.note("fetch and rebase")
    rc, head = sync(repo, main_ref, sh, clock, store, a, fix_replay_proofs)
    if rc is not None:
        return rc, head, set()
    assert head is not None  # sync answers no head only with a decided rc
    reds = gate_reds(repo, runs=runs, missing_row_said=missing_row_said, now=clock.time()) if waiting_supported(repo) else set()
    if reds and must_wait(repo, waiting_commits(repo, f"{remote()}/main", head), reds, store,
                                                                                    tick_facts=tick_facts, runs=runs, production=production, inbox=inbox):
        # checked already (before the lock, without the gate): only the cherry-pick onto `waiting` here
        return join(store, repo, log_path, a, head,
                    lambda commits: fixes_of(repo, commits, store, runs=runs, inbox=inbox)), head, reds
    return None, head, reds
