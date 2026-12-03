# agentctl, part `binfollowstep`: the sync loop's "bin follow" step: ~/bin, the live agentctl checkout, followed to main's newest green tests.yml run
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.binfollow import READ_EVERY, follow_step
from agentctl.selfci import SELF_REPO
from agentctl.ports import CheckoutRepo, InboxSink, RunsReader


def bin_follow(live: CheckoutRepo | None, runs: RunsReader, store: Any, now_: float, ran_at: dict[str, float], *,
               inbox: InboxSink) -> list[str]:
    """`live`, the live agentctl checkout (the root made it from this host's ~/bin; None where there is none: ci-runner, which
    runs the auto-pin's export), fast-forwarded to main's newest green tests.yml run (binfollow)."""
    if live is None:
        return []
    # listing: the newest 30 of tests.yml on main; only the newest decided-green one counts, a run left out is older than that
    return follow_step(live, lambda: runs.main_runs(SELF_REPO, "tests.yml", 30, fresh_for=READ_EVERY), store, now_, ran_at, inbox=inbox)
