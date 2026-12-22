# agentctl, part `gatesnapshot`: the gate read once per publish cycle: GitHub's state, the convergence pins and the state file
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.cistate import ci_state_write
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.recordingpins import refresh_pinned_recording
from agentctl.cirefresh import ci_state_refresh
from agentctl.caches import MainLooks


def gate_snapshot(o_r: str, repo: str, store: Any, *, clock: Clock, flow_bounds: dict[Any, Any], ran_at: dict[str, float],
                  runs: CiRuns, looks: MainLooks) -> dict[str, Any]:
    """ONE read of GitHub per cycle; everything the cycle publishes reads this snapshot. The pinned recording is
    refreshed with it (what PREDICTS MAIN RED compares a branch run's recording with) and the state file written."""
    snap = ci_state_refresh(o_r, write=False, store=store, clock=clock, flow_bounds=flow_bounds, runs=runs, looks=looks)
    refresh_pinned_recording(o_r, repo, store, ran_at, clock.time())
    ci_state_write(snap)
    return snap
