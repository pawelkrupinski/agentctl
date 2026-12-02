# agentctl, part `runnercapacity`: a job GitHub never gave a runner is infra with nothing tested: its job rerun once, one notice when it keeps happening
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass, field
from typing import Any, Protocol
from agentctl.classify import CAPACITY_KIND
from agentctl.forge import RED_CONCLUSIONS
from agentctl.forgeapi import api
from agentctl.paths import reds_dir
from agentctl.ports import InboxSink, RunsReader
from agentctl.runsigs import run_sigs
from agentctl.statefile import read_record, write_json

# THE NOTICE: this many capacity-lost runs of one workflow in a row (a rerun that is lost again counts) say the pool
# itself is short, not one unlucky run (Tool self-tests #750, #771, #775: GitHub's macOS arm64 capacity).
NOTICE_AFTER = 3


class JobRerunner(Protocol):
    """What the pass needs of the forge to run a job again: one job, by its id; raises when the forge refuses."""

    def rerun(self, o_r: str, job_id: int) -> None: ...


class GhJobRerunner:
    """POST actions/jobs/<id>/rerun: only that job (and what needs it), never the run's passed ones."""

    def rerun(self, o_r: str, job_id: int) -> None:
        api(o_r, "POST", f"actions/jobs/{job_id}/rerun")


@dataclass(frozen=True)
class CapacityHistory:
    """What was seen of one workflow's capacity-lost runs: the observations (a run and its update time: a rerun lost
    again is a new one), the runs already rerun, and whether the owner was told."""
    seen: tuple[str, ...] = ()
    reran: tuple[Any, ...] = ()
    noticed: bool = False

    @staticmethod
    def of(rec: dict[str, Any] | None) -> "CapacityHistory":
        rec = rec or {}
        return CapacityHistory(tuple(rec.get("seen") or ()), tuple(rec.get("reran") or ()), bool(rec.get("noticed")))

    def record(self) -> dict[str, Any]:
        return {"seen": list(self.seen), "reran": list(self.reran), "noticed": self.noticed}


@dataclass(frozen=True)
class CapacityDecision:
    """What one observation of a capacity-lost run calls for: its jobs rerun (once per run), the notice (once per
    streak), and the history after."""
    rerun: bool
    notice: bool
    history: CapacityHistory = field(default_factory=CapacityHistory)


def decide_capacity(history: CapacityHistory, run_id: Any, observation: str, limit: int = NOTICE_AFTER) -> CapacityDecision:
    """PURE. A run ended with a job no runner took: nothing was tested, so it is rerun once (a second loss of the same run
    is no new rerun), and `limit` observations in a row, never a green between, say it to the owner once."""
    if observation in history.seen:
        return CapacityDecision(False, False, history)
    seen = history.seen + (observation,)
    rerun = run_id not in history.reran
    notice = len(seen) >= limit and not history.noticed
    return CapacityDecision(rerun, notice, CapacityHistory(seen, history.reran + ((run_id,) if rerun else ()), history.noticed or notice))


def capacity_jobs(jobs: list[dict[str, Any]], lost: set[str]) -> list[dict[str, Any]]:
    """The run's jobs by the names its signatures say were lost to capacity."""
    return [j for j in jobs if j.get("name") in lost and j.get("databaseId")]


def notice_line(workflow: str, count: int, jobs: list[str]) -> str:
    return (f"RUNNER CAPACITY: {workflow}'s {', '.join(jobs)} got no runner {count} runs in a row (GitHub's hosted pool is "
            "short; nothing was tested, each was rerun once, no red opened) -- a capacity problem of GitHub's, move the job to "
            "a runner of ours or another label if it keeps happening")


def history_path(o_r: str, workflow: str) -> str:
    return reds_dir("capacity", f"{o_r}-{workflow}".replace("/", "_").replace(" ", "_") + ".json")


def rerun_lost(name: str, jobs: list[dict[str, Any]], o_r: str, rerunner: JobRerunner) -> list[str]:
    """Each lost job run again, what the forge said of each."""
    said = []
    for j in jobs:
        try:
            rerunner.rerun(o_r, int(j["databaseId"]))
            said.append(f"{name}: {j['name']} got no runner: rerun once (nothing was tested)")
        except (Exception, SystemExit) as e:
            said.append(f"{name}: {j['name']} got no runner: rerun refused ({str(e)[:160]})")
    return said


def lost_to_capacity(o_r: str, decided: dict[str, Any], name: str) -> set[str]:
    """The jobs of a workflow's newest decided run that no runner took (its cached signatures)."""
    if decided.get("conclusion") not in RED_CONCLUSIONS:
        return set()
    return {s["job"] for s in run_sigs(o_r, decided, name) if s.get("kind") == CAPACITY_KIND}


def capacity_pass(o_r: str, snap: dict[str, Any], *, runs: RunsReader, rerunner: JobRerunner, inbox: InboxSink) -> list[str]:
    """Each gate workflow's newest decided run: lost to capacity -> its lost jobs rerun once and, at the limit, the notice;
    any other end of the run closes the streak. Read the run, decide (decide_capacity), then rerun and write."""
    said: list[str] = []
    for g in snap.get("gate") or []:
        decided = g.get("decided")
        if decided:
            said += workflow_pass(o_r, g["name"], decided, runs=runs, rerunner=rerunner, inbox=inbox)
    return said


def workflow_pass(o_r: str, name: str, decided: dict[str, Any], *, runs: RunsReader, rerunner: JobRerunner, inbox: InboxSink) -> list[str]:
    path = history_path(o_r, name)
    history = CapacityHistory.of(read_record(path))
    lost = lost_to_capacity(o_r, decided, name)
    rid = decided.get("databaseId")
    d = decide_capacity(history, rid, f"{rid}@{decided.get('updatedAt')}") if lost else CapacityDecision(False, False, CapacityHistory())
    if d.history == history:
        return []
    said = rerun_lost(name, capacity_jobs(runs.run_jobs(o_r, rid), lost), o_r, rerunner) if d.rerun else []
    if d.notice:
        line = notice_line(name, len(d.history.seen), sorted(lost))
        inbox.write("red", line, [line], [], 0)
        said.append(line)
    write_json(path, d.history.record())
    return said
