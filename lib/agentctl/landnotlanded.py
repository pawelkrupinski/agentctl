# agentctl, part `landnotlanded`: `agentctl land`'s NOT LANDED lines: a stall and a refusal
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import ItemStore, RunsReader, TimeSource
from agentctl.queueknobs import knob_land_stall_min
from agentctl.repos import slug
from agentctl.waiting import tail_of
from agentctl.cireport import ci_why
from agentctl.landpatterns import REDGATE, TUNNEL_TROUBLE
from agentctl.landrun import stall_reason


def stalled(step: str, output: str, log_path: str) -> int:
    why = stall_reason(output) or f"no output and no CPU for {knob_land_stall_min():g} min"
    print(f"NOT LANDED: stalled {step}: {why}, so it was ended (the landing lock is free again). Last lines (full log "
          f"{log_path}):\n  {tail_of(output)}")
    return 1


def refused(store: ItemStore, repo: str, out: str, log_path: str, what: str, *, clock: TimeSource, missing_row_said: set[str],
            never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader) -> int:
    """Print the NOT LANDED line for a hook or push that said no: the red gate explained by ci-why, a tunnel hinted."""
    tail = "\n  ".join([l for l in out.splitlines() if l.strip()][-25:])
    if REDGATE.search(out):
        print(f"NOT LANDED: the red gate refused the push (main is red).\n  {tail}")
        try:
            print(ci_why(slug(repo), 4, repo=repo, store=store, runs=runs, clock=clock, retired=retired,
                           missing_row_said=missing_row_said, never_green_at=never_green_at)[1])
        except Exception as e:
            print(f"(agentctl ci-why failed: {e})")
        return 1
    hint = ""
    if TUNNEL_TROUBLE.search(out):
        hint = ("\n  HINT: the hook could not reach the remote (network?): `~/bin/agentctl env --check`, "
                "`gh auth status`, then land again.")
    print(f"NOT LANDED: {what}. Last lines (full log {log_path}):\n  {tail}{hint}")
    return 1
