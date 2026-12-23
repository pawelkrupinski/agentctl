# agentctl, part `redstepevidence`: the evidence a red is over or on its way to being: its check retired, its callers' runs, a run on the way, an old run
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import is_terminal
from agentctl.timefmt import iso_at
from agentctl.redretired import red_retired
from agentctl.redrecord import red_what
from agentctl.red import red_close, red_move, red_stop_holder
from agentctl.redfixes import red_run_on_way
from agentctl.redhistory import red_callable_evidence, red_flake_evidence
from agentctl.rednewerprobe import red_old_run, red_resolve_old
from agentctl.redstepitem import RedStepItem
from agentctl.redmissingdata import red_missing_data


class RedEvidence:
    """What says a red is over or about to be, read at the step's start: its check gone from main, its callers' runs
    proving it fixed, a run on the way that may fix it, an old run seen only now. Each answers the actions taken, or
    None for the next."""

    def __init__(self, item: RedStepItem) -> None:
        self.item = item

    def retired(self) -> Any:
        i = self.item
        if is_terminal("red", i.st):
            return None
        why = red_retired(i.o_r, i.d, i.t, runs=i.runs, clock=i.clock, retired=i.retired)
        if not why:
            return None
        red_close(i.store, i.it, "cleared", why, inbox=i.inbox)  # its check is gone from main: no run can ever clear it
        return [f"cleared {red_what(i.d)}: {why}"]

    def proven(self) -> Any:
        """Its callers' runs prove it fixed, or a flake's green run holding its fix -- fix-pending too: the usual end of such a red is its fixer's own
        `Fixes-Red:` landing, and no dispatch can verify a workflow_call-only workflow -- it waited RED_FIX_GIVEUP (6 h)
        there unread, then went back to a fixer. Recorded as a verified fix is: its own event, the holder told."""
        i = self.item
        d = i.d
        if i.st not in ("red", "offered", "leased", "blocked-external", "fix-pending"):
            return None
        proof = red_callable_evidence(d, i.snap, i.repo, i.o_r) or red_flake_evidence(d, i.obs, i.snap, i.repo)
        if not proof:
            return None
        line = f"FIX OK: {red_what(d)}: {proof}"
        i.inbox.write("red", line, [line], [], 0)
        i.store.close_offer(f"red:{i.it['id']}", "verified")
        red_stop_holder(i.store, i.key, "a run on main proves it fixed", "red verified")
        red_move(i.store, i.it, "verified", line,
                 data={"settled_run": (d.get("last_run") or {}).get("databaseId"), "proof": proof})
        return [line]

    def run_on_way(self) -> Any:
        """A RUN ON THE WAY MAY HAVE FIXED IT (issue 20261107T224109-5c81e4): wait for it, never a fixer meanwhile --
        ONCE per red (`way_awaited`): the run it awaited, decided, left the red offered again, and parking it on the next
        run holding some untrailered commit went on for 7 h (Identity takes #750-#754, 2026-12-07) with no fixer."""
        i = self.item
        way = None if i.live or i.block or i.d.get("way_awaited") else red_run_on_way(i.d, i.snap, i.repo, runs=i.runs)
        if not way:
            return None
        run, sha = way
        i.store.close_offer(f"red:{i.it['id']}", "fix-pending")
        line = (f"{red_what(i.d)}: {sha[:10]} on main reaches its failing job (no Fixes-Red): awaiting "
                f"#{run.get('number')}")
        red_move(i.store, i.it, "fix-pending", line, data={"way_awaited": run.get("number"), "fix": {
            "status": "verify", "at": i.t, "entry": None, "sha": "", "awaiting": run.get("number"),
            "verify_dispatched": iso_at(i.t), "verify": f"awaiting #{run.get('number')}, which contains {sha[:10]}"}})
        return [line]

    def missing_data(self) -> Any:
        """A RED THAT LACKED DATA is answered by a fresh recording, never a replay (the owner, 2026-12-05; redmissingdata.py)."""
        return red_missing_data(self.item)

    def old_run(self) -> Any:
        """AN OLD RED SEEN ONLY NOW (audit #7 surfaces a rarely run workflow): verified by a fresh run, or fixed."""
        i = self.item
        if not (i.st in ("red", "offered") and not i.live and not i.fix and not i.block):
            return None
        old = red_old_run(i.d, i.t)
        if not old:
            return None
        done = red_resolve_old(i.store, i.it, old, i.o_r, i.repo, i.t)
        if done is None:
            i.reread()  # no fresh run can check it: an ordinary red, offered below
        return done
