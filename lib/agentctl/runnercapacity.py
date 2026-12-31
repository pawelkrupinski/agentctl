# agentctl, part `runnercapacity`: a job GitHub never gave a runner, or whose runner was lost mid-run, is infra with nothing judged: its job rerun (up to RERUNS_PER_RUN times a run), one notice when it keeps happening
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol
from agentctl.classify import CAPACITY_KIND, RUNNER_LOST_KIND
from agentctl.forge import RED_CONCLUSIONS
from agentctl.forgeapi import api
from agentctl.paths import reds_dir
from agentctl.ports import InboxSink, RunsReader
from agentctl.runsigs import run_sigs
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_epoch

# THE NOTICE: this many capacity-lost runs of one workflow in a row (a rerun that is lost again counts) say the pool
# itself is short, not one unlucky run (Tool self-tests #750, #771, #775: GitHub's macOS arm64 capacity).
NOTICE_AFTER = 3
# THE RERUNS: a run whose lost job is lost again is rerun again, this many times in all (iOS #607, 2026-12-29: its
# macOS ui-tests got no runner twice, agentctl had rerun it once, and with nothing touching ios/ no new run came -- the
# workflow sat red with nothing tested for two days, under the streak's three-run notice). GitHub gives up on an
# unacquired job after ~15 min, so the reruns spread over about an hour; a run that is still lost after them is told.
RERUNS_PER_RUN = 4
# THE OLDER RUNS: a red run on main updated this recently is read for lost jobs whatever its workflow ran after it (Code
# reports 52637982434, 2026-12-31: a full run's rows take two days, and one-row dispatches created after it end first, so
# the full run, ending with `mutation (http)`'s runner lost, was never its workflow's newest decided run). The listing reads
# main's newest LOST_LISTING failed runs, once a tick.
LOST_RECENT_SECONDS = 6 * 3600
LOST_LISTING = 100


class JobRerunner(Protocol):
    """What the pass needs of the forge to run a job again: one job, by its id; raises when the forge refuses."""

    def rerun(self, o_r: str, job_id: int) -> None: ...

    def runner_name(self, o_r: str, job_id: int) -> str:
        """The runner that ran the job ('' when the forge does not say)."""
        ...


class GhJobRerunner:
    """POST actions/jobs/<id>/rerun: only that job (and what needs it), never the run's passed ones."""

    def rerun(self, o_r: str, job_id: int) -> None:
        api(o_r, "POST", f"actions/jobs/{job_id}/rerun")

    def runner_name(self, o_r: str, job_id: int) -> str:
        try:
            return str((api(o_r, "GET", f"actions/jobs/{job_id}") or {}).get("runner_name") or "")
        except (Exception, SystemExit):
            return ""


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
    """What one observation of a capacity-lost run calls for: its jobs rerun (up to RERUNS_PER_RUN times per run), the
    notice (once per streak), and the history after."""
    rerun: bool
    notice: bool
    history: CapacityHistory = field(default_factory=CapacityHistory)


def decide_capacity(history: CapacityHistory, run_id: Any, observation: str, limit: int = NOTICE_AFTER,
                    reruns: int = RERUNS_PER_RUN) -> CapacityDecision:
    """PURE. A run ended with a job no runner took: nothing was tested, so it is rerun, again each time the rerun is lost
    too, `reruns` times in all; `limit` observations in a row, never a green between, or one run still lost after its
    reruns, say it to the owner once."""
    if observation in history.seen:
        return CapacityDecision(False, False, history)
    seen = history.seen + (observation,)
    rerun = history.reran.count(run_id) < reruns
    notice = (len(seen) >= limit or not rerun) and not history.noticed
    return CapacityDecision(rerun, notice, CapacityHistory(seen, history.reran + ((run_id,) if rerun else ()), history.noticed or notice))


def capacity_jobs(jobs: list[dict[str, Any]], lost: set[str]) -> list[dict[str, Any]]:
    """The run's jobs by the names its signatures say were lost."""
    return [j for j in jobs if j.get("name") in lost and j.get("databaseId")]


def capacity_notice(workflow: str, count: int, jobs: list[str], runners: list[str]) -> str:
    return (f"RUNNER CAPACITY: {workflow}'s {', '.join(jobs)} got no runner {count} times in a row, runs and their reruns "
            f"(GitHub's hosted pool is short; nothing was tested, each run was rerun up to {RERUNS_PER_RUN} times, no red "
            "opened) -- a capacity problem of GitHub's, move the job to a runner of ours or another label if it keeps happening")


def runner_lost_notice(workflow: str, count: int, jobs: list[str], runners: list[str]) -> str:
    named = ", ".join(runners) or "a runner GitHub did not name"
    return (f"RUNNER LOST: {workflow}'s {', '.join(jobs)} lost the runner mid-job {count} times in a row, runs and "
            f"their reruns ({named}; GitHub's annotation: the runner stopped answering, nothing says the change failed, each run "
            f"was rerun up to {RERUNS_PER_RUN} times, no red opened) -- "
            "check that machine (its service, its network, its disk) if it keeps happening")


@dataclass(frozen=True)
class LostKind:
    """One way a job ends with nothing judged: its signature kind, where its streak is kept, what is said of each rerun and
    the notice's words."""
    kind: str
    history_dir: str
    cause: str
    notice: Callable[[str, int, list[str], list[str]], str]


LOST_KINDS = (LostKind(CAPACITY_KIND, "capacity", "got no runner", capacity_notice),
              LostKind(RUNNER_LOST_KIND, "runner-lost", "lost its runner", runner_lost_notice))


def history_path(o_r: str, workflow: str, history_dir: str = "capacity") -> str:
    return reds_dir(history_dir, f"{o_r}-{workflow}".replace("/", "_").replace(" ", "_") + ".json")


def rerun_lost(name: str, jobs: list[dict[str, Any]], o_r: str, rerunner: JobRerunner, cause: str) -> list[str]:
    """Each lost job run again, what the forge said of each."""
    said = []
    for j in jobs:
        try:
            rerunner.rerun(o_r, int(j["databaseId"]))
            said.append(f"{name}: {j['name']} {cause}: rerun (nothing was tested)")
        except (Exception, SystemExit) as e:
            said.append(f"{name}: {j['name']} {cause}: rerun refused ({str(e)[:160]})")
    return said


def lost_jobs_of(o_r: str, decided: dict[str, Any], name: str, kind: str, now: float) -> set[str]:
    """The jobs of a workflow's newest decided run that ended as `kind` (its cached signatures)."""
    if decided.get("conclusion") not in RED_CONCLUSIONS:
        return set()
    return _jobs_of_kind(run_sigs(o_r, decided, name, now), kind)


def _jobs_of_kind(sigs: list[dict[str, Any]], kind: str) -> set[str]:
    return {s["job"] for s in sigs if s.get("kind") == kind}


def capacity_pass(o_r: str, snap: dict[str, Any], now: float, *, runs: RunsReader, rerunner: JobRerunner, inbox: InboxSink) -> list[str]:
    """Each gate or outside workflow's newest decided run: lost (no runner, or the runner lost) -> its lost jobs rerun (up to RERUNS_PER_RUN times a run) and, at the
    limit, the notice; any other end of the run closes the streak. Then THE OLDER RUNS (older_lost_pass). Read the run,
    decide (decide_capacity), then rerun and write."""
    said: list[str] = []
    newest = []
    for g in (snap.get("gate") or []) + (snap.get("outside") or []):
        decided = g.get("decided")
        if decided:
            newest.append(decided.get("databaseId"))
            for lost_kind in LOST_KINDS:
                lost = lost_jobs_of(o_r, decided, g["name"], lost_kind.kind, now)
                said += workflow_pass(o_r, g["name"], decided, lost, lost_kind, runs=runs, rerunner=rerunner, inbox=inbox)
    return said + older_lost_pass(o_r, newest, now, runs=runs, rerunner=rerunner, inbox=inbox)


def older_lost_pass(o_r: str, newest: list[Any], now: float, *, runs: RunsReader, rerunner: JobRerunner, inbox: InboxSink) -> list[str]:
    """THE OLDER RUNS: each of main's failed runs that older_lost_runs keeps, its lost jobs passed to workflow_pass as a
    newest one's are; a run with none closes no streak."""
    said: list[str] = []
    for run in older_lost_runs(runs.listed(o_r, "--branch", "main", "--status", "failure", limit=LOST_LISTING) or [], newest, now):
        for lost_kind in LOST_KINDS:
            lost = lost_jobs_of(o_r, run, run["workflowName"], lost_kind.kind, now)
            if lost:
                said += workflow_pass(o_r, run["workflowName"], run, lost, lost_kind, runs=runs, rerunner=rerunner, inbox=inbox)
    return said


def older_lost_runs(failed: list[dict[str, Any]], newest: list[Any], now: float) -> list[dict[str, Any]]:
    """PURE. The completed red runs of `failed` (main's listing) updated within LOST_RECENT_SECONDS of `now` that are no
    workflow's newest decided run (`newest`, which the snapshot's pass reads)."""
    return [r for r in failed if r.get("status") == "completed" and r.get("conclusion") in RED_CONCLUSIONS
            and r.get("workflowName") and r.get("databaseId") not in newest
            and now - (iso_epoch(r.get("updatedAt")) or 0) <= LOST_RECENT_SECONDS]


def workflow_pass(o_r: str, name: str, decided: dict[str, Any], lost: set[str], lost_kind: LostKind, *, runs: RunsReader,
                  rerunner: JobRerunner, inbox: InboxSink) -> list[str]:
    path = history_path(o_r, name, lost_kind.history_dir)
    history = CapacityHistory.of(read_record(path))
    rid = decided.get("databaseId")
    d = decide_capacity(history, rid, f"{rid}@{decided.get('updatedAt')}") if lost else CapacityDecision(False, False, CapacityHistory())
    if d.history == history:
        return []
    jobs = capacity_jobs(runs.run_jobs(o_r, rid), lost) if d.rerun or d.notice else []
    said = rerun_lost(name, jobs, o_r, rerunner, lost_kind.cause) if d.rerun else []
    if d.notice:
        runners = sorted({r for r in (rerunner.runner_name(o_r, int(j["databaseId"])) for j in jobs) if r})
        line = lost_kind.notice(name, len(d.history.seen), sorted(lost), runners)
        inbox.write("red", line, [line], [], 0)
        said.append(line)
    write_json(path, d.history.record())
    return said
