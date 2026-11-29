# agentctl, part `w1judge`: W1's judgement of one open change: the batch that carries it, the clock it is aged by and why it is off
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.watchknobs import knob_w1_max
from agentctl.queuehold import hold_recovers_itself
from agentctl.conditions import open_conditions
from agentctl.changekind import change_hold_visible
from agentctl.redfixstall import W1_HARD_FACTOR, change_progress


# A WAITING CHANGE A BATCH CARRIES IS THE BATCH'S (2026-11-22 09:56Z: the gate went green, batch #94 left blocked-red at
# once and checked impact-same-file and film-codec on the new main -- a full round, the revert having moved identity code
# -- while W1 said of both "waiting for green while the gate is green", 170 min past their own deadlines).
BATCH_AT_WORK = ("assembling", "checking", "pushing", "bisecting")


def change_carrying_batch(st: Any, cid: str) -> Optional[dict[str, Any]]:
    """The open batch item whose members hold change cid, else None."""
    for b in st.items("batch", list(BATCH_AT_WORK) + ["blocked-red", "held"]):
        if cid in ((b.get("data") or {}).get("members") or []):
            return b
    return None


def w1_carried(st: Any, r: dict[str, Any], t: float) -> Optional[str]:
    """W1 of a batch's member -- waiting for green, or checking in a backlog batch, whose executor is its checker (no
    lease of its own: 2026-11-23, ci-row-scope-py in batch #107 read "no live checker"): "" while its batch at work
    carries it within the batch's deadline, else the words naming its batch; None for no batch's member."""
    b = change_carrying_batch(st, r["id"]) if r["state"] in ("waiting", "checking") else None
    if not b:
        return None
    late = t >= float(b.get("deadline") or 0)
    if b["state"] in BATCH_AT_WORK and not late:
        return ""
    return f"carried by batch {b['id']} ({b['state']}" + (", past its deadline" if late else "") + ")"


def w1_since(r: dict[str, Any]) -> float:
    """When W1 starts a change's clock: its queue entry's own creation. A re-queued change keeps its place's queue age
    (`since`: ordering, stats), but a rejected predecessor's hours are no time this entry waited (2026-11-25: an entry
    queued minutes before read "19 h old")."""
    return float(r.get("created") or r["since"])


class W1Judge:
    """W1's verdict on one open change: whether it is off, and why -- stranded, without an item, carried by a batch
    past its deadline, what its state's table says, held by the red gate -- or within what its state allows."""

    def __init__(self, st: Any, t: float, red_since: float, holding: Any) -> None:
        self.st, self.t, self.red_since, self.holding = st, t, red_since, holding
        self.lim = knob_w1_max()
        self.conds = open_conditions(st)

    def _off(self, r: dict[str, Any], it: dict[str, Any], carried: Optional[str]) -> Optional[str]:
        """Why the change is off, from what stops it first; None when its state's table has no complaint."""
        stranded = any(c["key"] == f"change-stranded-{r['id']}" for c in self.conds)
        if stranded:
            return "STRANDED, no queue entry carries it"
        if not it:
            return "no item"
        if carried and r["state"] == "checking":
            return carried
        return change_progress(self.st, it, self.t)

    def _under_gate(self, off: Optional[str], r: dict[str, Any]) -> Optional[str]:
        """off, as a waiting change's words say the gate holds it."""
        if off is None and r["state"] == "waiting" and not self.red_since:
            return "waiting for green while the gate is green" if self.holding is not None else \
                "waiting for green, the gate unread (no CI snapshot)"
        if r["state"] == "waiting" and self.holding:
            return (f"{off}; " if off else "") + f"held by the red gate: {self.holding}"
        return off

    def _due(self, age: float) -> bool:
        """Whether a change of this age is past what W1 allows before it looks (while main is red, from the red's start)."""
        return age >= self.lim and not (self.red_since and age < self.red_since + self.lim)

    def _progressing(self, age: float, it: dict[str, Any]) -> bool:
        """A change with no complaint is let go within the hard bound, and past it when a hold recovers itself (a REGEN
        NEEDED hold: its own recovery escalates it once, changelap.py regen_hold_overdue)."""
        return age < W1_HARD_FACTOR * self.lim + (self.red_since or 0) or \
            bool(it and hold_recovers_itself(change_hold_visible(self.st, it, {}, self.t)))

    def offence(self, r: dict[str, Any]) -> Optional[tuple[float, str]]:
        """(its age, why it is off) when the change is overdue and off, else None."""
        age = self.t - w1_since(r)
        if not self._due(age):
            return None
        it = self.st.item("change", r["id"]) or {}
        carried = w1_carried(self.st, r, self.t)
        if carried == "":
            return None  # its batch carries it, within the batch's own deadline: the batch's bounds judge it
        off = self._off(r, it, carried)
        off = self._under_gate(carried if off is None and carried else off, r)
        if off is None and self._progressing(age, it):
            return None
        return age, off or f"past {W1_HARD_FACTOR} x its bound, though its state still says it progresses"
