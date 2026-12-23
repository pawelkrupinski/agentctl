# agentctl, part `landerrevived`: a lander revived: the red's record of it and the inbox line saying so
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at
from agentctl.paths import tilde
from agentctl.lander import lander_name
from agentctl.redrecord import red_what
from agentctl.ports import InboxSink


def record_revived(store: Any, off: Any, b: Any, brief: dict[str, Any], wt: Any) -> None:
    """The red's blame record names how and where its lander was revived."""
    it = store.item("red", off["item"].split(":", 1)[1])
    if it:
        store.update_item("red", it["id"], it["version"], {"blame": dict(
            b, revived={"at": iso_at(store.clock()), "how": brief["mode"], "worktree": wt})})


def announce_revived(inbox: InboxSink, u: Any, lander: Any, brief: dict[str, Any], wt: Any) -> str:
    """The inbox line saying the lander was revived (written under the worktree), returned as the verdict."""
    reverted = "was reverted" if brief["reverted"] else "could not be reverted (it fixes forward)"
    line = (f"LANDER REVIVED: {red_what(u)}: {lander_name(lander)} -- its change {brief['change']} {reverted} -- "
            f"{'resumed' if brief['mode'] == 'resume' else 'continued from its transcript'} in {tilde(wt)} "
            "to fix it and land it again (`claude agents`)")
    inbox.write("red", line, [line], [], 0, cwd=wt)
    return line
