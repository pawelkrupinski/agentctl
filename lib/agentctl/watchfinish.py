# agentctl, part `watchfinish`: a watch item's verdict kept on it: the event to its author, the worktree closed on green, a red attached
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Sequence
from agentctl.core import print_error
from agentctl.landwatch import watch_event
from agentctl.redopen import red_attach
from agentctl.worktreeclose import close_worktree
from agentctl.ports import Item, RedStore, RunsReader


def finish_watch(st: RedStore, it: Item, state: str, line: str, red_runs: Sequence[tuple[str, int | None]], told: bool = False, *,
                 runs: RunsReader) -> None:
    """The watch item's verdict (ok / red / unknown), kept on it for a later follower (`verdict`); its event goes to
    its author's inbox unless told (a follower printed it to the author already); on ok its worktree closed, on red
    the red machine takes each red run, its author offered first. An `unknown` item a follower re-watched keeps the
    re-watch's verdict as its `outcome`, the claim given up with it."""
    dd = it["data"]
    if it["state"] == "unknown":
        st.update_item("watch", it["id"], it["version"], {"verdict": line, "outcome": state, "followed_by": None,
                                                          "followed_until": 0})
    else:
        ev = watch_event(it, line, code={"ok": 0, "red": 3}.get(state, 2))
        if told:
            ev["audience"] = {}
        st.transition("watch", it["id"], state, it["version"], data={"verdict": line}, event={**ev, "cause": "ci-verdict"})
    if state == "ok" and not told and dd.get("close") and os.path.isdir(dd["close"]):
        print_error(close_worktree(dd["close"], st.clock()))
    for wf, n in red_runs:
        try:
            red_attach(st, wf, n, author={"session": dd.get("session"), "worktree": dd.get("worktree")}, runs=runs)
        except (Exception, SystemExit) as e:
            print_error(f"watch {it['id'][:10]}: could not attach {wf} #{n} ({str(e)[:120]})")
