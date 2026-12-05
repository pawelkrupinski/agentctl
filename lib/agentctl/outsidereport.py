# agentctl, part `outsidereport`: ci-why's reds outside the gate: the runs of the workflows no push waits for
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Collection, Optional
from agentctl.timefmt import age_since
from agentctl.repos import gated_repo
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.redretired import red_run_retired
from agentctl.ciwhy import outside_from_snap
from agentctl.outsideflows import outside_gate
from agentctl.ask import clean_cut
from agentctl.reportholders import ReportHolders, Row
from agentctl.redblockcauses import CRASH_LOOP_CAUSE, DECISION_CAUSE


def hushed(others: list[Row], holders: ReportHolders, silenced: Collection[str]) -> list[Row]:
    """The outside rows whose every open red the owner silenced: they stay in the full report, never in the owner's line."""
    return [o for o in others if (ks := holders.keys_of(o[0], o[1])) and all(k in silenced for k in ks)]


def outside_runs(o_r: str, snap: Optional[dict[str, Any]], *, runs: CiRuns) -> tuple[list[Row], Any]:
    """(the reds outside the gate, why they could not be listed or None): from the snapshot when given."""
    if snap:
        return outside_from_snap(snap, runs=runs), snap.get("outside_error")
    if not gated_repo(o_r):
        return [], None
    try:
        return outside_gate(o_r, runs=runs), None
    except Exception as e:  # the gate's verdict stands without them
        return [], e


def outage_cause(st: Optional[dict[str, Any]]) -> Optional[str]:
    """The outage a red is blocked on, None for any other state. A decision or the fixers' crash loop is no outage: its
    red reads WAITING ON YOU: <question>."""
    cause = (st or {}).get("cause") if (st or {}).get("state") == "blocked-external" else None
    return cause if cause and cause not in (DECISION_CAUSE, CRASH_LOOP_CAUSE) else None


def outage_line(cause: str, until: Any, names: list[str], ask: tuple[Any, Any]) -> str:
    """ONE line per outage, naming the reds it blocks."""
    return (f"{cause} down \u2192 blocks: {', '.join(names)}" + (f" (auto-clears when {until})" if until else "")
            + (f" -- WAITING ON YOU: {clean_cut(ask[0], 160)} -- {ask[1]}" if ask and ask[0] else ""))


class OutsideReport:
    """The runs outside the gate, sorted: proven fixed (no red), red, and never green on main (untracked)."""

    def __init__(self, o_r: str, others: list[Row], others_err: Any, holders: ReportHolders, *, runs: CiRuns, clock: Clock, retired: dict[Any, Any],
                 silenced: Collection[str] = ()) -> None:
        self.others_err = others_err
        self.holders = holders
        self.clock = clock
        proven = [o for o in others if self._proven_fixed(o)]
        reds = [o for o in others if o not in proven and not red_run_retired(o_r, o[0], o[1], runs=runs, clock=clock, retired=retired)]
        never = [o for o in reds if (o[0], o[1].get("databaseId")) in holders.untracked]  # never green on main: untracked
        self.proven, self.others, self.never = proven, [o for o in reds if o not in never], never
        self.silenced = hushed(self.others, holders, silenced)  # told to the owner nowhere (silence.py), shown in the full report
        self.silenced_keys = sorted({k for o in self.silenced for k in holders.keys_of(o[0], o[1])})

    def _proven_fixed(self, o: Row) -> bool:
        """A RUN ITS CALLERS PROVED FIXED is no red, though it stays its callable-only workflow's newest run on main for
        good."""
        return bool((self.holders.state_of(o[0], o[1]) or {}).get("state") == "verified")

    def lines(self) -> list[str]:
        """The reds outside the gate, the never-green runs and the ones proven fixed."""
        out: list[str] = []
        if self.others_err is not None:
            out.append(f"outside the gate: could not list main's runs ({self.others_err})")
        if self.others:
            out.append("Outside the gate (red, not blocking a push; oldest first):")
        for name, r, since, count in self.others:
            out.append(f"  {name}: RED for {age_since(since, self.clock.time())} since {since} ({count} failed run"
                            f"{'s' if count != 1 else ''}; newest run {r['databaseId']} #{r.get('number')}) -- "
                            f"`agentctl ci-why {r['databaseId']}`")
            out += self.holders.holder_lines(name, r, "    ")
        if self.never:
            out.append("Untracked (never green on main: no red, no fixer, no alert until its first green run):")
        for name, r, _since, _count in self.never:
            out.append(f"  {name}: newest run {r['databaseId']} #{r.get('number')}: "
                            f"{self.holders.untracked[(name, r.get('databaseId'))]}")
        if self.proven:
            out.append("Proven fixed outside the gate (no red; it runs only when called, so its newest run on main "
                            "stays red):")
        for name, r, _since, _count in self.proven:
            out.append(f"  {name}: newest run {r['databaseId']} #{r.get('number')} -- `agentctl ci-why {r['databaseId']}`")
            out += self.holders.holder_lines(name, r, "    ")
        return out

    def summary_reds(self) -> list[str]:
        """The reds outside the gate, ONE line per outage naming the reds it blocks."""
        reds: list[str] = []
        causes: dict[str, tuple[Any, list[str], tuple[Any, Any]]] = {}
        for name, r, _since, _count in (o for o in self.others if o not in self.silenced):
            st = self.holders.state_of(name, r)
            cause = outage_cause(st)
            if cause:
                causes.setdefault(cause, (st.get("until"), [], (st.get("ask"), st.get("ask_how"))))[1].append(name)
                continue
            reds.append(f"{name} #{r.get('number')} \u2192 {self.holders.short_of(name, r)}")
        return [outage_line(c, u_, ns, q_) for c, (u_, ns, q_) in causes.items()] + reds


