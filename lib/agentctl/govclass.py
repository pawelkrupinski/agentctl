# agentctl, part `govclass`: the governor's classes, in priority order, and the class a change's check runs in
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.changekind import facts_for
from agentctl.redland import may_land_on_red
from agentctl.ports import InboxSink

# red (a change carrying Fixes-Red for a red run; a red fixer's worktree), check (a pre-commit check), agent (an agent's
# own sbt), measure (identity-measure*), suite (agentctl's own test suite); gov.py: waiters queue in this order.
GOV_CLASSES = {"red": 0, "check": 1, "agent": 2, "measure": 3, "suite": 4}


def gov_class_of(repo, commits, reds, st=None, *, tick_facts, runs, production, inbox: InboxSink):
    """red when the commits' Fixes-Red names an open red -- the gate's (reds) or any other the store has open: the
    change's red fix, THE RED-LANDING RULE's (redland.may_land_on_red) -- else check."""
    return "red" if may_land_on_red(facts_for(reds, st, tick_facts), repo=repo, commits=commits, store=st, runs=runs,
                            production=production, inbox=inbox).red_fix else "check"
