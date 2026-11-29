# agentctl, part `reddecisionlook`: the command that shows the owner a red's state
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statefile import read_record
from agentctl.owners import owner_record_path
from agentctl.redqueuefamily import red_queue_family


def decision_look_command(d: Any) -> str:
    """The command that shows the owner a red's state: `red status -v`, and the family's notebook when it has one."""
    nb = (read_record(owner_record_path(red_queue_family(d))) or {}).get("notebook")
    return "~/bin/agentctl red status -v" + (f"; less {nb}" if nb else "")
