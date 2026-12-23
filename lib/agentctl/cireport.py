# agentctl, part `cireport`: the CI report: ci_why's explanation of main's runs and who holds each red, composed of the holders, the gate rows and the outside report
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Collection, Optional
from agentctl.cistate import ci_state_load
from agentctl.gatesummary import capped
from agentctl.reportholders import ReportHolders
from agentctl.gateexplain import run_report
from agentctl.gaterows import GateRows
from agentctl.localreport import LocalReport
from agentctl.outsidereport import OutsideReport, outside_runs
from agentctl.branchreport import branch_lines, branch_summary


def ci_why(o_r: str, tail: int = 6, run_id: Any = None, repo: Optional[str] = None, summary: bool = False,
           snap: Optional[dict[str, Any]] = None, *, store: Any, runs: Any, clock: Any, retired: dict[Any, Any],
           missing_row_said: set[str], never_green_at: dict[Any, Any], silenced: Collection[str] = ()) -> tuple[bool, str]:
    """(red, text). run_id: explain that one run; else the gating workflows' newest decided runs on main, each red row
    followed by who holds it (`fixing: <its state, holder or offer>`; never NOBODY). summary: text is the status line's one line, without the reds in `silenced` (the owner's silences:
    silenceread.py; the caller reads them once): the line counts them and the full report still lists them."""
    if run_id:
        return True, run_report(o_r, run_id, tail, repo, runs=runs)
    r = GateReport(o_r, tail, repo, summary, snap, store, runs=runs, clock=clock, retired=retired,
                   missing_row_said=missing_row_said, never_green_at=never_green_at, silenced=silenced)
    r.gate_rows()
    r.local_rows()
    r.flake_rows()
    head = f"ci-why {o_r}: " + ("main is RED for the gate" if r.red else "main is green for the gate")
    r.outside_rows()
    r.branch_rows()
    return r.red, (r.summary_line() if summary else "\n".join([head] + r.out))


class GateReport:
    """ci-why's reading of main: the gate's newest decided runs, the local checks, the flakes, the reds outside the gate
    and the branch reds, each red with who holds it (its item in the store: the tick acts, ci-why only renders). out:
    the report's lines; parts: each gate row's word for the one-line summary."""

    def __init__(self, o_r: str, tail: int, repo: Optional[str], summary: bool, snap: Optional[dict[str, Any]],
                 store: Any, *, runs: Any, clock: Any, retired: dict[Any, Any], missing_row_said: set[str],
                 never_green_at: dict[Any, Any], silenced: Collection[str] = ()) -> None:
        now = clock.time()
        self.out: list[str] = []
        self.parts: list[str] = []
        self.red = False
        self.gate = GateRows(o_r, tail, repo, summary, snap, runs=runs, clock=clock, now=now, retired=retired, missing_row_said=missing_row_said)
        others, others_err = outside_runs(o_r, snap, runs=runs)
        self.local = LocalReport(o_r, repo, now)
        self.bsnap = snap or ci_state_load(o_r, now)  # the branch reds come from the snapshot only (the processor writes it)
        self.holders = ReportHolders(o_r, self.gate.gate, others, self.local.repo, self.bsnap, store, summary, runs=runs, clock=clock, now=now,
                                     missing_row_said=missing_row_said, never_green_at=never_green_at)
        self.outside = OutsideReport(o_r, others, others_err, self.holders, runs=runs, clock=clock, retired=retired,
                                   silenced=silenced)

    def gate_rows(self) -> None:
        self.gate.render(self.holders)
        self.out += self.gate.out
        self.parts += self.gate.parts
        self.red = self.gate.red

    def local_rows(self) -> None:
        lines, parts = self.local.render(self.holders)
        self.out += lines
        self.parts += parts

    def flake_rows(self) -> None:
        self.out += self.holders.flake_lines()

    def outside_rows(self) -> None:
        self.out += self.outside.lines()

    def branch_rows(self) -> None:
        """The branch reds (from the snapshot), each run's predicting unit with who holds it."""
        blines = branch_lines(self.bsnap)
        if blines:
            self.out += blines + self.holders.predicting_lines()

    def summary_line(self) -> str:
        local = [p_ for p_ in self.parts if p_.startswith("local")]
        head = "gate RED (" + "; ".join(p_ for p_ in self.parts if p_ not in local) + ")" if self.red else "gate green"
        return head + self._summary_tail(capped(self.outside.summary_reds() + local), branch_summary(self.bsnap))

    def _summary_tail(self, reds: list[str], bsum: str) -> str:
        hushed = len(self.outside.silenced_keys)
        quiet = not reds and not bsum and not hushed and not self.red and self.outside.others_err is None
        return ((" \u00b7 reds: " + "; ".join(reds) if reds else "") + (" \u00b7 no reds" if quiet else "")
                + (" \u00b7 " + bsum if bsum else "") + (f" \u00b7 {hushed} silenced" if hushed else ""))
