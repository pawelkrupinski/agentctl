# agentctl, part `redtickobserve`: the red tick's observing half: the gate observed, early reds added, a check never green on main set apart
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redrecord import red_obs_for
from agentctl.reduntracked import red_note_untracked, red_split_untracked
from agentctl.redgate import red_observe_gate
from agentctl.redseen import red_observe
from agentctl.redtickstage import tick_stage
from agentctl.redearlyread import early_observed
from agentctl.ports import RunsReader, TimeSource


def tick_observation(store: Any, o_r: Any, repo: Any, snap: Any, t: Any, primary: Any, early: Any, *, clock: TimeSource, missing_row_said: set[str], never_green_at: dict[Any, Any], runs: RunsReader) -> Any:
    """(observed reds or None for an unread gate, the untracked ones): the gate observed, early reds added
    (redearly.py), and A CHECK NEVER GREEN ON MAIN set apart as untracked (reduntracked.py: listed for red status -v)."""
    obs = None
    if snap:
        obs = tick_stage("could not observe", lambda: red_obs_for(
            o_r, red_observe(o_r, repo, snap, missing_row_said=missing_row_said, runs=runs, now=t) if primary else red_observe_gate(o_r, snap, runs=runs, now=t)),
            after=": nothing opens or clears this tick")
    obs = early_observed(store, o_r, snap, t, obs, early)  # EARLY REDS (redearly.py): failed jobs of running runs
    untracked = {}
    if obs is not None:
        obs, untracked = red_split_untracked(store, o_r, obs, t, ci_runs=runs, clock=clock, never_green_at=never_green_at)
        tick_stage("could not note the untracked reds", lambda: red_note_untracked(store, o_r, untracked))
    return obs, untracked
