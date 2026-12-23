# agentctl, part `queuegatewait`: whether a checked change waits behind main's red gate (joined to `waiting`) or is pushed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import waiting_supported
from agentctl.queuefailure import known_red_words
from agentctl.redfixes import fixes_of
from agentctl.redland import may_land_on_red
from agentctl.changekind import facts_for
from agentctl.waiting import must_wait, waiting_commits
from agentctl.redgatereds import gate_reds
from agentctl.entryjoin import queue_join
from agentctl.ports import InboxSink, RunsReader


class GateWait:
    """One checked change against main's red gate: `join_or_clear` joins it to `waiting` when it must wait, else says it
    may be pushed (and whether as a tools-only change failing only as main's gate fails)."""

    def __init__(self, repo: str, d: str, e: dict[str, Any], tree: str, st: Any, *, missing_row_said: set[str],
                 production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> None:
        self.inbox = inbox
        self.repo, self.d, self.e, self.tree, self.st = repo, d, e, tree, st
        self.missing_row_said, self.production, self.runs, self.tick_facts = missing_row_said, production, runs, tick_facts

    def join_or_clear(self, base: str, head: str) -> tuple[bool, bool]:
        """(joined, tools_only_known_red): joined to `waiting` behind the red, or cleared to push."""
        repo, st, runs, e = self.repo, self.st, self.runs, self.e
        commits = waiting_commits(self.tree, base, head)
        reds = gate_reds(repo, runs=runs, missing_row_said=self.missing_row_said, now=st.clock()) if waiting_supported(repo) else set()
        # a gate red's fix failing only as main fails lands: no wait
        landing = may_land_on_red(facts_for(reds, st, self.tick_facts), e, repo, commits, st, runs=runs, production=self.production, inbox=self.inbox)
        known = e.get("known_red")
        # policy: known-red-tools
        kr = None if landing.gate_fix or landing.tools_only_known_red else known
        if kr or (reds and must_wait(repo, commits, reds, st, tick_facts=self.tick_facts, runs=runs, production=self.production, inbox=self.inbox)):
            queue_join(st, repo, self.d, e, self.tree, head, known_red_words(kr), runs=runs, inbox=self.inbox)
            return True, landing.tools_only_known_red
        fixes_of(repo, commits, st, runs=runs, inbox=self.inbox)  # its Fixes-Red trailers checked (fix_check caches each verdict and tells
        # the author of one that counts for nothing)
        return False, landing.tools_only_known_red
