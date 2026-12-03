# agentctl, part `batchdriftrun`: a batch tip's drift run, adopted by an executor started again: the run it dispatched, kept beside the batch, collected not redone
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Protocol
from agentctl.statefile import read_record, unlink_file, write_json
from agentctl.forge import forge_actions_run
from agentctl.landrun import run_watched
from agentctl.waitingdir import wlog


# A DRIFT CHECK IS ~50 MINUTES OF CI, AND AN EXECUTOR STARTED AGAIN ADOPTS IT (2026-12-03, batch #177: three reconciler
# restarts -- agentctl self-pushes and a ci-runner deploy -- each started the executor again, and each time
# batch_drift_check ran `scripts/identity-drift-ci <tip>` from the start, a second Identity takes run dispatched
# while the first had finished green). The check is now two steps, the same as the batch's check, whose remote run is
# adopted: DISPATCH (`--no-wait`: the run id) and COLLECT (`--run <id>`). The id is kept in the batch's state dir
# before the wait; an executor that finds it asks GitHub for that run and waits for it or collects it, and dispatches
# again only when it has none, it was another baseline's (`--against`), or it was cancelled. A step that gave a
# verdict (or none, judged) drops the id, so a confirming second check of the same tip is a fresh run.
REDISPATCH_STATUSES = ("cancelled",)
JUDGED_RCS = (0, 1, 2)  # clean, red, no verdict: the run was read; 3 (waiting timed out) and a stall keep the id


class DriftRuns(Protocol):
    """What the drift check takes of the forge: a run's status word (forge.github_run_status), None when GitHub has none."""

    def status(self, rid: str) -> str | None: ...


class ForgeDriftRuns:
    """DriftRuns over GitHub (the leaf: one run read)."""

    def __init__(self, o_r: str) -> None:
        self.o_r = o_r

    def status(self, rid: str) -> str | None:
        return (forge_actions_run(self.o_r, rid) or {}).get("status")


def record_path(d: str, tip: str) -> str:
    return os.path.join(d, f"drift-{tip[:10]}.run.json")


def recorded_run(record: Any) -> str | None:
    """The run id a kept record names."""
    return str(record["run"]) if isinstance(record, dict) and record.get("run") else None


def adoptable_run(record: Any, against_main: bool, status: str | None) -> str | None:
    """The run id of a kept record worth waiting for or collecting: the same baseline, GitHub knows the run and it was
    not cancelled (queued, running, success, or a failure whose rows the script judges). Else None: dispatch."""
    same_baseline = isinstance(record, dict) and bool(record.get("against")) == against_main
    return recorded_run(record) if same_baseline and status is not None and status not in REDISPATCH_STATUSES else None


def run_id_of(rc: int | None, out: str) -> str | None:
    """The run id `identity-drift-ci --no-wait` printed as its last line (it exited 0)."""
    lines = [line.strip() for line in (out or "").splitlines() if line.strip()]
    return lines[-1] if rc == 0 and lines and lines[-1].isdigit() else None


class DriftStep:
    """One tip's drift run: dispatched or adopted, then collected. `argv` is the script and the tip (and its baseline)."""

    def __init__(self, d: str, tip: str, argv: list[str], against_main: bool, runs: DriftRuns, tree: str,
                 env: dict[str, str], stall: Any) -> None:
        self.d, self.tip, self.argv, self.against_main, self.runs = d, tip, argv, against_main, runs
        self.tree, self.env, self.stall = tree, env, stall
        self.path = record_path(d, tip)

    def step(self, extra: list[str], name: str) -> tuple[int | None, str]:
        return run_watched(self.argv + extra, self.tree, self.env, os.path.join(self.d, f"drift-{self.tip[:10]}"), name,
                           stall=self.stall, quiet_ok=True)

    def adopted(self) -> str | None:
        record = read_record(self.path, None)
        rid = recorded_run(record)
        return adoptable_run(record, self.against_main, self.runs.status(rid) if rid else None)

    def dispatched(self) -> tuple[str | None, tuple[int | None, str]]:
        """(the new run's id, its dispatch's (rc, output)); the id None when the dispatch gave none."""
        rc, out = self.step(["--no-wait"], "drift-dispatch")
        rid = run_id_of(rc, out)
        if rid is not None:
            write_json(self.path, {"run": rid, "against": self.against_main})
            wlog(self.d, f"the drift check of {self.tip[:10]}: dispatched run {rid}")
        return rid, (rc, out)

    def acquired(self) -> tuple[str | None, tuple[int | None, str]]:
        """(the run to collect, the failed dispatch's (rc, output) when there is none): the earlier executor's, else new."""
        rid = self.adopted()
        if rid is None:
            return self.dispatched()
        wlog(self.d, f"the drift check of {self.tip[:10]}: adopting its run {rid} (an earlier executor dispatched it)")
        return rid, (None, "")

    def collected(self, rid: str) -> tuple[int | None, str]:
        rc, out = self.step(["--run", rid], "drift")
        if rc in JUDGED_RCS:
            unlink_file(self.path)
        return rc, out

    def run(self) -> tuple[int | None, str]:
        """(rc, output) of the check: its run adopted from an earlier executor, or dispatched, and collected."""
        rid, failed = self.acquired()
        return failed if rid is None else self.collected(rid)
