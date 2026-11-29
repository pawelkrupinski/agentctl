# agentctl, part `redcommands`: `agentctl red <sub>`'s router: the subcommands that name no repo, then the table's handler for the repo they name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.context import Context
from agentctl.redprobe import cmd_red_probe
from agentctl.redleasecmds import red_am_fixer, red_command_repo
from agentctl.redsubcommands import red_subcommands


def cmd_red(a: Any, clock: Any, st: Any, registry: Any, *, ctx: Context) -> Any:
    if a.rcmd == "am-fixer":
        return red_am_fixer()
    if a.rcmd == "probe":
        return cmd_red_probe(a, clock, ctx.runner)
    o_r = red_command_repo(a)
    handlers = red_subcommands(registry, ctx=ctx)
    return handlers[a.rcmd](a, st, o_r) if a.rcmd in handlers else 2
