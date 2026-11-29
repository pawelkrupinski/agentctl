# agentctl, part `orphancovered`: an open change item whose head carries every commit of an orphan
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.gitrepo import commit_known
from agentctl.onmain import landed_state


def orphan_covered_by(wt: str, items: dict[str, Any]) -> Optional[str]:
    """The id of an open change item whose head carries every commit of the orphan (by patch or content), else None."""
    for it in items.get("open") or []:
        head = (it.get("data") or {}).get("head")
        if not head or not commit_known(wt, head):
            continue
        if landed_state(wt, head, "HEAD").landed:  # unknown (git cannot compare): not covered
            found: str = it["id"]
            return found
    return None
