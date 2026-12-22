# agentctl, part `branchreport`: ci-why's section and the status line on the branch reds
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.gatesummary import capped
from agentctl.fixerblockers import short_flow
from agentctl.runowners import owner_text
from agentctl.branchreds import branch_reds, entry_predicts
from agentctl.branchroute import branch_red_line
from agentctl.ports import Snapshot


def branch_lines(snap: Snapshot | None) -> list[str]:
    """ci-why's section on the branch reds."""
    reds = branch_reds(snap)
    if not reds:
        return []
    out = [f"Branch reds (runs on measure/check/fixer branches; {len(reds)}):"]
    for e in reds:
        out.append("  " + branch_red_line(e).removeprefix("BRANCH RED: ")
                   + f" -- `agentctl ci-why {e['run']['databaseId']}`")
    return out


def branch_summary(snap: Snapshot | None) -> str:
    """`branch reds: N → owner (workflow #n[ PREDICTS MAIN RED]); ...` for the status line, or ''."""
    reds = branch_reds(snap)
    if not reds:
        return ""
    parts = [f"{owner_text(e.get('owner'), short=True)} ({short_flow(e['workflow'])} #{e['run'].get('number')}"
             + (" PREDICTS MAIN RED" if entry_predicts(e) else "") + ")" for e in reds]
    return f"branch reds: {len(reds)} → " + "; ".join(capped(parts))
