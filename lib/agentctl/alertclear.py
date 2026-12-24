# agentctl, part `alertclear`: whether an open alert still stands: its red, condition or gate probed, cleared when what it said is over
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, TypeVar
import os
import re
from agentctl.core import remote, dir_exists
from agentctl.onmain import landed_state
from agentctl.timefmt import iso_epoch
from agentctl.statefile import read_record
from agentctl.cistate import state_path
from agentctl.statemachines import MACHINES
from agentctl.redrecord import red_what
from agentctl.conditions import open_conditions
from agentctl.alertroute import ALERT_RED_KINDS, RoutingStore, alert_kind_of
from agentctl.watchknobs import knob_alert_network_grace, knob_alert_orphan_probe


ALERT_RED_PROBED = {"BLOCKED", "RED_BUDGET", "DIAGNOSED", "FIXER_FAILED", "FIX_FAILED", "FIX_UNVERIFIED",
                    "FIX_NOT_COUNTED", "RED_DISPATCHED", "LAUNCH_FAILED", "RED_FLAKE", "RED_AUTHOR", "RED_REVERT",
                    "RED_BLAME", "RED_RELAND"} | ALERT_RED_KINDS


T = TypeVar("T")


def alert_context_get(pass_memo: dict[str, Any], name: str, load: Callable[[], T]) -> T:
    """One read per reconcile pass of what several alerts' probes ask (the open reds, conditions, batches, the gate)."""
    if name not in pass_memo:
        pass_memo[name] = load()
    return pass_memo[name]


def alert_open_reds(st: RoutingStore) -> list[dict[str, Any]]:
    return st.items("red", [s for s, spec in MACHINES["red"].items() if not spec.terminal])


def red_run_numbers(d: dict[str, Any]) -> set[str]:
    """The run numbers (as text) red data d carries: its last run's and every run it spans."""
    return {str((d.get("last_run") or {}).get("number") or "")} | {str(r) for r in d.get("runs") or []}


def alert_red_named(d: dict[str, Any], verdict: str) -> bool:
    """Does verdict name red d: its `decide <key>`, or `<workflow> #<run>` for ANY run the red carries -- one red item
    spans every run failing its way (red_attach_obs moves last_run on), and an alert names the run it was written
    against (review 2026-11-07: a FIX FAILED for #2128 closed as 'its red is closed' once the open red was at #2140)."""
    key = str(d.get("key") or "")
    if key and re.search(r"\bdecide " + re.escape(key) + r"\b", verdict):
        return True
    prefix = red_what(d).split(" [", 1)[0].rsplit(" #", 1)[0]  # '[<repo> ]<workflow>'
    return any(re.search(re.escape(f"{prefix} #{n}") + r"(?!\d)", verdict) for n in red_run_numbers(d) if n and n != "None")


def alert_gate() -> list[Any]:
    return _gate_of(read_record(state_path()))


def _gate_of(state: dict[str, Any] | None) -> list[Any]:
    return ((state or {}).get("ci") or {}).get("gate") or []


def alert_gate_decided_after(gate: list[dict[str, Any]], at: float) -> bool:
    """True when every gate workflow has a run decided that was created after `at` (main is linear: it covers every
    commit landed before); False when the gate snapshot (alert_gate) cannot be read."""
    if not gate:
        return False
    for g in gate:
        created = ((g.get("decided") or {}).get("createdAt")) or ""
        c = iso_epoch(created)
        if c is None:
            return False
        if c <= at:
            return False
    return True


def _network_open(conditions: list[dict[str, Any]]) -> bool:
    return any(c.get("kind") == "NETWORK" for c in conditions)


class AlertClearing:
    """The condition an alert names, probed from its kind and verdict: one `applies_*` / probe pair per condition (a red,
    an orphan's worktree, a watch's gate, the network, a held batch), the first that applies deciding."""

    def __init__(self, st: RoutingStore, item: str, e: dict[str, Any], t: float, pass_memo: dict[str, Any]) -> None:
        self.st, self.item, self.t, self.pass_memo = st, item, t, pass_memo
        self.kind, self.verdict = alert_kind_of(e), str(e.get("verdict") or "")
        self.at = float(e.get("first_at") or e.get("at") or t)

    def applies_red(self) -> bool:
        return self.kind in ALERT_RED_PROBED and not self.item.startswith("red:")

    def red_closed(self) -> str | None:
        v = self.verdict
        if not (re.search(r" #\d+", v) or re.search(r"\bdecide \w+", v)):
            return None
        reds = alert_context_get(self.pass_memo, "reds", lambda: alert_open_reds(self.st))
        return None if any(alert_red_named(r["data"], v) for r in reds) else "its red is closed (no open red names it)"

    def applies_orphan(self) -> bool:
        return self.kind == "UNLANDED_ORPHAN" or self.item.startswith("orphan:")

    def _orphan_worktree(self) -> str | None:
        m = re.search(r"(~?/\S+)", self.item[len("orphan:"):] if self.item.startswith("orphan:") else self.verdict)
        return os.path.expanduser(m.group(1).rstrip(":,;")) if m else None

    def orphan_landed(self) -> str | None:
        wt = self._orphan_worktree()
        if wt is None:
            return None
        if not dir_exists(wt):
            return "its worktree is gone"
        probed = self.pass_memo.setdefault("probed", {})
        if self.t - float(probed.get(self.item) or 0) < knob_alert_orphan_probe():
            return None
        probed[self.item] = self.t
        state = landed_state(wt, f"refs/remotes/{remote()}/main", "HEAD")
        return "its commits are on main" if state.landed else None  # unknown (git cannot compare): not resolved

    def applies_watch(self) -> bool:
        return self.verdict.startswith("WATCH UNKNOWN") or self.item.startswith("watch:")

    def gate_decided(self) -> str | None:
        gate = alert_context_get(self.pass_memo, "gate", alert_gate)
        return "a later gate run has decided (its commit is covered)" if alert_gate_decided_after(gate, self.at) else None

    def applies_network(self) -> bool:
        return self.kind == "NETWORK"

    def network_back(self) -> str | None:
        if self.t - self.at < knob_alert_network_grace():
            return None
        conds = alert_context_get(self.pass_memo, "conditions", lambda: open_conditions(self.st))
        return None if _network_open(conds) else "the network is back (no NETWORK condition open)"

    def applies_held(self) -> bool:
        return self.verdict.startswith("HELD:") or self.item.startswith("batch:")

    def _batch_named(self) -> Callable[[dict[str, Any]], bool] | None:
        """Whether a held batch is the one the alert names (by its tip or its id), None when it names none."""
        tip = re.match(r"HELD: the batch check of ([0-9a-f]{7,})", self.verdict)
        if tip:
            return lambda b: str((b["data"] or {}).get("tip") or "").startswith(tip.group(1))
        named = re.match(r"HELD: the batch (\S+) ", self.verdict)
        bid = self.item[len("batch:"):] if self.item.startswith("batch:") else (named[1] if named else None)
        return (lambda b: b["id"] == bid) if bid else None

    def batch_moved(self) -> str | None:
        held = alert_context_get(self.pass_memo, "held", lambda: self.st.items("batch", ["held"]))
        named = self._batch_named()
        if named is None:
            return None
        return None if any(named(b) for b in held) else "its batch moved on (no longer held)"

    def cleared(self) -> str | None:
        cases = ((self.applies_red, self.red_closed), (self.applies_orphan, self.orphan_landed),
                 (self.applies_watch, self.gate_decided), (self.applies_network, self.network_back),
                 (self.applies_held, self.batch_moved))
        return next((probe() for applies, probe in cases if applies()), None)


def alert_probe_cleared(st: RoutingStore, item: str, e: dict[str, Any], t: float, pass_memo: dict[str, Any]) -> str | None:
    """Why the alert's condition has cleared, or None (still live, or nothing to tell by)."""
    return AlertClearing(st, item, e, t, pass_memo).cleared()
