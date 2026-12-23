# agentctl, part `reportholders`: ci-why's reading of who holds each red: its item in the store, and the flakes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import print_error
from agentctl.redrecord import red_active, red_what
from agentctl.redunits import gate_red_units, local_units
from agentctl.reduntracked import red_untracked_runs
from agentctl.redseen import gate_run_rows, outside_run_rows, predict_units
from agentctl.redview import red_lines, red_view
from agentctl.redrunview import red_view_of_units

Row = tuple[Any, ...]  # a gate row (name, decided, newer, (since, count)), an outside one (name, run, since, count)


class ReportHolders:
    """Who holds each red, read from the store (the tick acts; ci-why only renders). states: each red run's state by
    (workflow, run id); units_of: its red units by the same key; flakes: the flaky reds; untracked: the outside runs
    never green on main, with why. Nothing is read when the store cannot tell: the gate's verdict stands without it."""

    def __init__(self, o_r: str, gate: list[Row], others: list[Row], lrepo: Any, bsnap: Any, store: Any, summary: bool,
                 *, runs: Any, clock: Any, now: float, missing_row_said: set[str], never_green_at: dict[Any, Any]) -> None:
        self.store = store
        self.states: dict[Any, Any] = {}
        self.units_of: dict[Any, list[Any]] = {}
        self.flakes: list[Any] = []
        self.untracked: dict[Any, Any] = {}
        try:  # who holds each red: its item in the store (the tick acts; ci-why only renders)
            mine = runs.main_runs_of(o_r)
            rows = gate_run_rows(o_r, gate, mine, runs=runs, missing_row_said=missing_row_said)
            units = gate_red_units(o_r, rows, outside_run_rows(others, mine), rereads=0 if summary else None, now=now)
            units += local_units(lrepo, now) + predict_units(o_r, bsnap, now)
            for u in units:
                self.units_of.setdefault((u["workflow"], u["run"].get("databaseId")), []).append(u)
            self.states = red_view_of_units(store, units)
            self.flakes = [it for it in red_active(store).values() if it["data"].get("red_kind") == "flake"]
            self.untracked = red_untracked_runs(store, o_r, units, ci_runs=runs, clock=clock, never_green_at=never_green_at)
        except (Exception, SystemExit) as e:  # who is fixing is information: the gate's verdict stands without it
            print_error(f"red: could not tell who is fixing ({str(e)[:160]})")

    def state_of(self, name: str, run: dict[str, Any]) -> Any:
        return self.states.get((name, run.get("databaseId")))

    def keys_of(self, name: str, run: dict[str, Any]) -> list[str]:
        """The keys of the run's open reds (none for a run proven fixed or unheld)."""
        return list((self.state_of(name, run) or {}).get("keys") or [])

    def short_of(self, name: str, run: dict[str, Any]) -> str:
        """The red's state in one word, `?` when nobody holds it."""
        st = self.state_of(name, run)
        return st["short"] if st else "?"

    def holder_lines(self, name: str, run: dict[str, Any], indent: str = "  ") -> list[str]:
        return list(red_lines(self.state_of(name, run), indent))

    def predicting_lines(self) -> list[str]:
        """Who holds each run whose red predicts main's next one (a branch's)."""
        out: list[str] = []
        for units in self.units_of.values():
            x = next((x for x in units if x.get("predicts")), None)
            if x:
                out += self.holder_lines(x["workflow"], x["run"], "    ")
        return out

    def flake_lines(self) -> list[str]:
        """The flaky reds (passed on the next run with no fix), each with who is fixing it."""
        if not self.flakes:
            return []
        out = ["Flaky (passed on the next run with no fix; a red until a fix lands and a run proves it):"]
        for it in self.flakes:
            out.append(f"  {red_what(it['data'])}: {str(it['data'].get('line'))[:120]}")
            out.append(f"    fixing: {red_view(self.store, it)[0]}")
        return out
