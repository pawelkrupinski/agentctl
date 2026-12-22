# agentctl, part `invariantreds`: the invariants of the reds and the changes: W1 (a change lands within what its state allows), W2 (a red is held or offered), WR, WA (agentctl's own CI red, covered by its red's fixer)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Callable
from agentctl.invariantinputs import InvariantInputs
from agentctl.invariantw1 import inv_w1
from agentctl.redfixinvariant import inv_wr
from agentctl.invariantw2 import inv_w2
from agentctl.selfci import SELF_REPO, inv_wa
from agentctl.redcover import red_cover
from agentctl.redorphan import inv_wo


# each invariant of this part is checked as fn(inputs): ONE signature for the table, its own parameters bound here
RED_INVARIANTS: dict[str, Callable[[InvariantInputs], Any]] = {
    "W1": lambda i: inv_w1(i.clock, i.store, i.landed_looked),
    "WR": lambda i: inv_wr(i.clock, i.store, runs=i.runs, tick_facts=i.tick_facts, production=i.production,
                                       identity_known=i.identity_known, inbox=i.inbox),
    "W2": lambda i: inv_w2(i.clock, i.store, runs=i.runs, link_reads=i.link_reads, looks=i.looks),
    # WA, agentctl's own CI: its red's fixer is its remedy (escalationtable.py RED-COVERED), said by red_cover
    "WO": lambda i: inv_wo(i.clock, i.store),
    "WA": lambda i: inv_wa(i.clock, i.store, ci_runs=i.runs, cover=partial(red_cover, i.store, SELF_REPO))}
