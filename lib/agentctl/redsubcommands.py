# agentctl, part `redsubcommands`: the table of `agentctl red <sub>`'s subcommands: which function answers each
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Callable
from agentctl.ports import InboxSink, RunsReader
from agentctl.redcli import red_cmd_auto
from agentctl.reddispatchcmd import red_cmd_dispatch
from agentctl.redstatus import red_status
from agentctl.redtrail import red_cmd_history
from agentctl.fixerlife import red_fixer
from agentctl.ownerlaunch import red_owner
from agentctl.redblockcmd import red_block
from agentctl.redleasecmds import red_cmd_unblame, red_cmd_unblock
from agentctl.redclaimcmds import red_cmd_lease, red_cmd_owner_push


def red_subcommands(registry: Any, *, now: Callable[[], float], runs: RunsReader, inbox: InboxSink, blocker: dict[Any, Any],
                    status_text: Callable[[Any, bool], str]) -> dict[str, Callable[..., Any]]:
    """{subcommand: handler(a, st, o_r)} of the red subcommands that act on one watched repo."""
    return {"block": lambda a, st, o_r: red_block(st, o_r, a, registry, runs=runs),
            "unblock": partial(red_cmd_unblock, runs=runs), "owner-push": partial(red_cmd_owner_push, runs=runs, inbox=inbox),
            "claim": partial(red_cmd_lease, runs=runs), "beat": partial(red_cmd_lease, runs=runs),
            "release": partial(red_cmd_lease, runs=runs),
            "status": lambda a, st, o_r: red_status(st, getattr(a, "verbose", False), getattr(a, "live", False), now=now, text_of=status_text),
            "history": red_cmd_history, "auto": red_cmd_auto, "owner": lambda a, st, o_r: red_owner(a, st, inbox=inbox),
            "fixer": lambda a, st, o_r: red_fixer(a, st, inbox=inbox), "unblame": partial(red_cmd_unblame, runs=runs, inbox=inbox),
            "dispatch": partial(red_cmd_dispatch, runs=runs, blocker=blocker, inbox=inbox)}
