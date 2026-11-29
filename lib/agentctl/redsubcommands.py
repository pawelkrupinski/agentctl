# agentctl, part `redsubcommands`: the table of `agentctl red <sub>`'s subcommands: which function answers each
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Callable
from agentctl.context import Context
from agentctl.redcli import red_cmd_auto
from agentctl.reddispatchcmd import red_cmd_dispatch
from agentctl.redstatus import red_status
from agentctl.fixerlife import red_fixer
from agentctl.ownerlaunch import red_owner
from agentctl.redblockcmd import red_block
from agentctl.redleasecmds import red_cmd_unblame, red_cmd_unblock
from agentctl.redclaimcmds import red_cmd_lease, red_cmd_owner_push


def red_subcommands(registry: Any, *, ctx: Context) -> dict[str, Callable[..., Any]]:
    """{subcommand: handler(a, st, o_r)} of the red subcommands that act on one watched repo."""
    return {"block": lambda a, st, o_r: red_block(st, o_r, a, registry, ctx=ctx),
            "unblock": partial(red_cmd_unblock, ctx=ctx), "owner-push": partial(red_cmd_owner_push, ctx=ctx),
            "claim": partial(red_cmd_lease, ctx=ctx), "beat": partial(red_cmd_lease, ctx=ctx),
            "release": partial(red_cmd_lease, ctx=ctx),
            "status": lambda a, st, o_r: red_status(st, getattr(a, "verbose", False), getattr(a, "live", False), ctx=ctx),
            "auto": red_cmd_auto, "owner": lambda a, st, o_r: red_owner(a, st),
            "fixer": lambda a, st, o_r: red_fixer(a, st), "unblame": partial(red_cmd_unblame, ctx=ctx),
            "dispatch": partial(red_cmd_dispatch, ctx=ctx)}
