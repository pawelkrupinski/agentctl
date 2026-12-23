# agentctl, part `gaterows`: ci-why's rows for the gate workflows: each one's newest decided run, a red one explained
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.redretired import red_run_retired
from agentctl.gating import GATING_CHECKS_FILE
from agentctl.ciwhy import gate_from_snap, gate_report_only, gate_runs
from agentctl.timefmt import age_since
from agentctl.fixerblockers import short_flow
from agentctl.runexplain import explain_run
from agentctl.gateexplain import explain_reds
from agentctl.reportholders import ReportHolders, Row


class GateRows:
    """The report's lines for the gate workflows: gate is each one's newest decided run, explained is each red one's
    explanation. render() fills out (the lines), parts (each row's word for the one-line summary) and red (a row holds a push)."""

    def __init__(self, o_r: str, tail: int, repo: Optional[str], summary: bool, snap: Optional[dict[str, Any]],
                 *, runs: Any, clock: Any, now: float, retired: dict[Any, Any], missing_row_said: set[str]) -> None:
        self.runs, self.clock, self.retired, self.missing_row_said = runs, clock, retired, missing_row_said
        self.o_r, self.tail, self.repo, self.summary = o_r, tail, repo, summary
        self.out: list[str] = []
        self.parts: list[str] = []
        self.red = False
        self.gate: list[Row] = gate_from_snap(snap, runs=runs) if snap else gate_runs(o_r, runs=runs)
        self.explained = explain_reds(o_r, self.gate, summary, tail, repo, now)

    def render(self, holders: ReportHolders) -> None:
        for name, decided, newer, (since, count) in self.gate:
            nov = self.runs.main_runs_of(self.o_r).no_verdict.get(name)
            if nov and not self.summary:
                self.out.append(f"{name}: newest run {nov['databaseId']} #{nov.get('number')}: NO VERDICT (incomplete: "
                                "only `verdict complete` failed -- a takes row skipped, cancelled or missing; no red, no "
                                "fixer); the gate reads the newest complete run, and the next complete run decides")
            self._gate_row(holders, name, decided, newer, since, count)

    def _gate_row(self, holders: ReportHolders, name: str, decided: Any, newer: Any, since: Any, count: Any) -> None:
        if not decided:
            self.out.append(f"{name}: no decided run on main")
            self.parts.append(f"{short_flow(name)} ?")
            return
        run = f"run {decided['databaseId']} #{decided.get('number')}"
        if decided["conclusion"] == "success":
            self.out.append(f"{name}: GREEN ({run})")
            self.parts.append(f"{short_flow(name)} green")
            return
        retired = red_run_retired(self.o_r, name, decided, runs=self.runs, clock=self.clock, retired=self.retired)
        if retired:  # its check is gone from main: no run can clear it, it gates nothing and no fixer is offered it
            self.out.append(f"{name}: RETIRED ({run}, {decided['conclusion']}): {retired} -- no red")
            self.parts.append(f"{short_flow(name)} retired")
            return
        report, why = gate_report_only(self.o_r, name, decided, runs=self.runs, missing_row_said=self.missing_row_said)
        if report:  # red only in checks the registry calls unproven: it reports, it holds no push
            self.out.append(f"{name}: RED, REPORT ONLY ({run}, {decided['conclusion']}): {why} ({GATING_CHECKS_FILE}) "
                            "-- holds no push")
            self.out += holders.holder_lines(name, decided)
            self.parts.append(f"{short_flow(name)} report-only")
            return
        self._red_row(holders, name, decided, newer, since, count)

    def _red_row(self, holders: ReportHolders, name: str, decided: Any, newer: Any, since: Any, count: Any) -> None:
        self.red = True
        pending = f"; newer run {newer['databaseId']} (#{newer.get('number')}) {newer.get('status')} may clear it" if newer else ""
        streak = f"; red for {age_since(since, self.clock.time())} ({count} failed run{'s' if count != 1 else ''})" if count else ""
        self.out.append(f"{name}: RED (run {decided['databaseId']} #{decided.get('number')}, {decided['conclusion']}"
                        f"{streak}){pending}")
        self.out += holders.holder_lines(name, decided)
        if not self.summary:
            lines, num = self.explained.get(name) or explain_run(self.o_r, decided, self.tail, self.repo)
            self.out += lines
            self.out.append(f"  clears when: a later {name} run on main is green, or every pushed commit touching a "
                            f"production path carries `Fixes-Red: {num}` (or `Fixes-Red: {decided['databaseId']}`) or "
                            "names another run of this red episode failing the same way; tools-only commits land while red")
        self.parts.append(f"{short_flow(name)} #{decided.get('number')} \u2192 {holders.short_of(name, decided)}")

