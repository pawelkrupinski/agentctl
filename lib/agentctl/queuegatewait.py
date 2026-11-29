# agentctl, part `queuegatewait`: whether a checked change waits behind main's red gate (joined to `waiting`) or is pushed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.core import remote
from agentctl.repos import waiting_supported
from agentctl.queuefailure import keys_text
from agentctl.redfixes import fixes_of
from agentctl.redland import may_land_on_red
from agentctl.changekind import facts_for
from agentctl.waiting import must_wait, waiting_commits
from agentctl.entrychecks import queue_join
from agentctl.redgatereds import gate_reds


class GateWait:
    """One checked change against main's red gate: `join_or_clear` joins it to `waiting` when it must wait, else says it
    may be pushed (and whether as a tools-only change failing only as main's gate fails)."""

    def __init__(self, repo: str, d: str, e: dict[str, Any], tree: str, st: Any, *, ctx: Any) -> None:
        self.repo, self.d, self.e, self.tree, self.st, self.ctx = repo, d, e, tree, st, ctx

    def join_or_clear(self, base: str, head: str) -> tuple[bool, bool]:
        """(joined, tools_only_known_red): joined to `waiting` behind the red, or cleared to push."""
        repo, st, ctx, e = self.repo, self.st, self.ctx, self.e
        commits = waiting_commits(self.tree, base, head)
        reds = gate_reds(repo, runs=ctx.runs, missing_row_said=ctx.caches.missing_row_said) if waiting_supported(repo) else set()
        # a gate red's fix failing only as main fails lands: no wait
        landing = may_land_on_red(facts_for(reds, st, ctx.caches.tick_facts), e, repo, commits, st, runs=ctx.runs, production=ctx.caches.production)
        known = e.get("known_red")
        # policy: known-red-tools
        kr = None if landing.gate_fix or landing.tools_only_known_red else known
        if kr or (reds and must_wait(repo, commits, reds, st, tick_facts=ctx.caches.tick_facts, runs=ctx.runs, production=ctx.caches.production)):
            queue_join(st, repo, self.d, e, self.tree, head, known_red_words(kr), runs=ctx.runs)
            return True, landing.tools_only_known_red
        fixes_of(repo, commits, st, runs=ctx.runs)  # its Fixes-Red trailers checked (fix_check caches each verdict and tells
        # the author of one that counts for nothing)
        return False, landing.tools_only_known_red


def known_red_words(kr: Any) -> Optional[str]:
    """Why a change failing only where main fails waits (not held against it), or None."""
    if not kr:
        return None
    return (f"its checks failed only where {remote()}/main fails too ({keys_text(kr['keys'])}: "
            f"{'; '.join(kr['where'])}): not held against it; it lands with the batch once main is green "
            "or the red's fix lands")
