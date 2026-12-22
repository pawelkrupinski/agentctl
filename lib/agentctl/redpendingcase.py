# agentctl, part `redpendingcase`: the fix-pending red judged on one tick: its item, its fix, what the tick read, and the moves every stage makes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at, parse_time
from agentctl.redknobs import knob_red_fix_giveup
from agentctl.ports import InboxSink, RunsReader
from agentctl.redrecord import red_what, snap_latest
from agentctl.red import red_move, red_stop_holder
from agentctl.redoffer import red_offer
from agentctl.redverifyslot import red_fix_unverifiable
from agentctl.librarypin import LibraryPins
from agentctl.librarypingit import GitLibraryPins
from agentctl.caches import MainLooks


class PendingCase:
    """A fix-pending red on one tick: the red, its fix as the queue holds it, the gate's observation and snapshot, and
    what a stage may do with it (refresh it, offer it again, verify it, give it up)."""

    def __init__(self, store: Any, it: dict[str, Any], fix: Any, gone: Any, obs: Any, snap: Any, facts: Any, repo: Any,
                 o_r: Any, t: float, *, inbox: InboxSink, runs: RunsReader, looks: MainLooks, pins: LibraryPins = GitLibraryPins()) -> None:
        self.inbox, self.runs, self.looks, self.pins = inbox, runs, looks, pins
        self.store, self.fix, self.gone, self.obs, self.snap = store, fix, gone, obs, snap
        self.facts, self.repo, self.o_r, self.t = facts, repo, o_r, t
        self.it = it
        self.d = it["data"]
        self.f = self.d.get("fix") or {}
        self.sha, self.holds = "", False
        self.last: dict[str, Any] = {}

    def refresh(self, it: dict[str, Any]) -> None:
        """Read the red again, as the store has it now."""
        self.it = it
        self.d, self.f = it["data"], it["data"]["fix"]

    def reload(self) -> None:
        self.refresh(self.store.item("red", self.it["id"]))

    @property
    def what(self) -> str:
        return str(red_what(self.d))

    def other_fix(self) -> bool:
        """Another fix than this red's own is on its way: it is the one verified now."""
        return bool(self.fix and self.fix.get("sha") != self.f["sha"])

    def cleared(self) -> bool:
        return bool(self.obs is not None and self.gone)

    def give_up_after(self) -> float:
        return float(knob_red_fix_giveup())

    def history_with(self, h: dict[str, Any]) -> list[Any]:
        return (self.d.get("history") or []) + [h]

    def entry(self, holder: Any, outcome: str, **extra: Any) -> dict[str, Any]:
        return {"at": iso_at(self.t), "holder": holder, "outcome": outcome, **extra}

    def attempts(self) -> int:
        return int(self.d.get("attempts") or 0) + 1

    def offered_again(self, line: str, said: str, **data: Any) -> list[str]:
        """The red goes back to a fixer: `line` in its history, `said` for the tick."""
        red_offer(self.store, self.it, line, data={"fix": None, **data})
        return [said]

    def offered_again_with(self, h: dict[str, Any], said: str) -> list[str]:
        return self.offered_again(f"{self.what}: {h['outcome']}", said, history=self.history_with(h))

    def fix_ok(self, line: str, close: bool = True, stop: tuple[str, str] | None = None) -> list[str]:
        """FIX OK: the red is verified and the owner told."""
        self.inbox.write("red", line, [line], [], 0)
        if close:
            self.store.close_offer(f"red:{self.it['id']}", "verified")
        if stop:
            red_stop_holder(self.store, self.d["key"], *stop)
        red_move(self.store, self.it, "verified", line)
        return [line]

    def unverifiable(self, why: str) -> list[str]:
        return red_fix_unverifiable(self.store, self.it, why, self.t)

    def latest_run(self) -> dict[str, Any]:
        return snap_latest(self.snap, self.d.get("workflow"))

    def run_after_fix(self, last: dict[str, Any], slack: float = 0) -> bool:
        """The latest decided run `last` of the red's workflow is newer than its fix."""
        return bool(last.get("updatedAt")) and parse_time(last["updatedAt"]).timestamp() > float(self.f.get("at") or 0) + slack
