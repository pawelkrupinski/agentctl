# agentctl, part `gateline`: the gate's summary line for the status line: read from a snapshot's own state and published
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.core import attempt, print_error
from agentctl.silenceread import silenced_keys
from agentctl.cireport import ci_why
from agentctl.gatesummary import publish_gate_summary


def publish_gate_line(o_r: str, snap: dict[str, Any], repo: str, store: Any, *, clock: Clock, retired: dict[Any, Any],
                      missing_row_said: set[str], never_green_at: dict[Any, Any], runs: CiRuns) -> None:
    """The summary line of the gate read in `snap`, published for the status line (stamped with the snapshot's own time)."""
    silenced = attempt(lambda: frozenset(silenced_keys(store, float(snap["at"]))), frozenset(), catch=(Exception,))  # read once; unread: shown
    _red, line = ci_why(o_r, summary=True, snap=snap, repo=repo, store=store, runs=runs, clock=clock, retired=retired,
                        missing_row_said=missing_row_said, never_green_at=never_green_at, silenced=silenced)
    publish_gate_summary(o_r, line.splitlines()[-1], epoch=snap["at"])


def gate_skipped(error: BaseException) -> None:
    """A publish cycle that failed: said, and the old summary file left to age out (fail-closed)."""
    print_error(f"gate summary: skipped ({str(error).replace('agentctl: ', '')[:200]})")
