# agentctl, part `redunits`: the failing units of a gate's runs and of main's local checks, and the observation of a red they make, keyed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Iterable
from agentctl.ports import Observation, RedUnit, Run, Snapshot
from agentctl.statefile import read_record
from agentctl.core import git, remote
from agentctl.workflows import LOCAL_FLOW
from agentctl.classify import NO_RED_KINDS, norm_line
from agentctl.agewords import fmt_age
from agentctl.paths import reds_dir
from agentctl.forge import RED_CONCLUSIONS
from agentctl.runsigs import run_names, signature
from agentctl.redrecord import red_key
from agentctl.redepisode import RedEpisode, streak_budget


# -- what is red now: one observation per key, from the CI-state snapshot
def red_units(o_r: str, name: str, decided: Run, runs: list[Run], sigs: list[dict[str, Any]], gate: bool, budget: list[int] | None = None, *, now: float) -> list[RedUnit]:
    """The failing jobs of one red run as units: [{workflow, job, kind, line, run, runs, names, gate}]. budget: the
    tick's re-reads of stale streak signatures (a one-element list; default knobs.STREAK_REREADS)."""
    episode = RedEpisode(o_r, name, runs, budget if budget is not None else streak_budget(), now=now)
    sigs = [s for s in sigs if s.get("kind") not in NO_RED_KINDS]  # a `verdict complete` or a job no runner took, beside a real failure, is no red
    # (job_is_verdict_report: reporting only)
    units = [{"workflow": name, "job": s["job"], "kind": s["kind"], "line": s["line"], "run": decided, "runs": runs,
              "names": episode.failing(s["job"], s["line"], decided), "gate": gate} for s in sigs]
    if not units:  # no failed job listed (or none readable): the run itself is the red
        units.append({"workflow": name, "job": "?", "kind": "unclear", "line": "", "run": decided, "runs": runs,
                      "names": set(run_names(decided)), "gate": gate})
    return units


def sigs_no_verdict(sigs: list[dict[str, Any]]) -> bool:
    """A run's signatures say it decided nothing: its only failures are `verdict complete` (kind incomplete) or jobs no
    runner took (kind capacity: runnercapacity.py reruns those)."""
    kinds = {s.get("kind") for s in sigs or []}
    return bool(kinds) and kinds <= NO_RED_KINDS


def gate_red_units(o_r: str, rows: Iterable[tuple[str, Run | None, list[Run], bool]], others: Iterable[tuple[str, Run | None, list[Run], bool]] = (), rereads: int | None = None, *, now: float) -> list[RedUnit]:
    """The red units of ci-why's rows: [(name, decided, runs, gate)] -> units (signatures read, cached; at most
    `rereads` (knobs.STREAK_REREADS) stale streak runs read again per call -- the tick's; the status line's summary none)."""
    units = []
    budget = streak_budget() if rereads is None else [rereads]
    for name, decided, runs, gate in list(rows) + list(others):
        if not decided or decided.get("conclusion") not in RED_CONCLUSIONS:
            continue
        sigs, _unread = RedEpisode(o_r, name, runs, budget, now=now).reference_sigs(decided)  # unread: said and kept there
        if sigs_no_verdict(sigs):
            continue  # an incomplete run (only `verdict complete` failed): no verdict, no red, no fixer
        units += red_units(o_r, name, decided, runs, sigs, gate, budget, now=now)
    return units


KIND_ORDER = {"test": 0, "unclear": 1, "infra": 2}


def lineless_failure(line: Any) -> bool:
    """A failure line that says nothing of its own: empty, or only the name of a step that failed."""
    return not norm_line(line) or str(line).startswith("step failed:")


def unit_key(u: dict[str, Any]) -> str:
    """The red key of a unit. An infra-shaped failure with no error line of its own (a runner, a crashed leg, a timing
    report that failed because others did) is ONE red for the workflow's run, never one per job: one cause, one fixer."""
    if u.get("key"):
        return u["key"]
    if u["kind"] in ("infra", "unclear") and lineless_failure(u.get("line")):
        return red_key(u["workflow"], "infra", "infra-shaped, no error line")
    return red_key(u["workflow"], u["job"], u["line"])


def new_observation(key: str, u: dict[str, Any]) -> dict[str, Any]:
    """The first observation of the red `key`, from its unit."""
    run = {k: u["run"].get(k) for k in ("number", "databaseId", "headSha", "createdAt", "updatedAt")}
    red_kind = u.get("red_kind") or ("predicts" if u.get("predicts") else "local" if u["workflow"] == LOCAL_FLOW
                                     else "gate" if u["gate"] else "outside")
    return {"key": key, "workflow": u["workflow"], "jobs": [u["job"]], "job": u["job"], "kind": u["kind"],
            "line": (u.get("line") or "")[:300], "run": run, "names": set(u.get("names") or ()),
            "gate": bool(u["gate"]), "red_kind": red_kind, "predicts": u.get("predicts"), "runs_list": u.get("runs") or []}


def red_obs_of_units(units: list[RedUnit]) -> dict[str, Observation]:
    """{key: observation}: the units grouped by key (a matrix of jobs failing the same way is one red)."""
    obs = {}
    for u in sorted(units, key=lambda u: KIND_ORDER.get(u["kind"], 1)):
        key = unit_key(u)
        o = obs.get(key)
        if o is None:
            obs[key] = new_observation(key, u)
        else:
            o["jobs"] = sorted(set(o["jobs"]) | {u["job"]})
            o["names"] |= set(u.get("names") or ())
    return obs


def stuck_obs(snap: Snapshot | None) -> dict[str, Observation]:
    """Audit #8: the snapshot's stuck runs (undecided past STUCK_FACTOR x their workflow's p90) as infra reds."""
    units = []
    snap = snap or {}
    for s in snap.get("stuck") or []:
        if s.get("queued") or s.get("waits_on"):
            continue  # waiting its turn behind busy runners, or on the run it dispatched: not a stuck run
        r = s["run"]
        units.append({"key": red_key(s["name"], "stuck", "stuck run"), "workflow": s["name"], "job": "stuck",
                      "kind": "infra", "red_kind": "stuck-run", "gate": s["name"] in {g["name"] for g in snap.get("gate") or []},
                      "line": f"run #{r.get('number')} undecided for {fmt_age(s['age'])} (limit {fmt_age(s['limit'])}"
                              + (f", {s['limit_from']})" if s.get("limit_from") else ")"),
                      "run": r, "runs": [], "names": run_names(r)})
    return red_obs_of_units(units)


def local_red() -> dict[str, Any]:
    return read_record(reds_dir("local.json")) or {}


def current_main(repo: str | None) -> str | None:
    r = git(repo, "rev-parse", "--verify", "-q", f"{remote()}/main", check=False) if repo else None
    return r.stdout.strip() if r is not None and r.returncode == 0 else None


def local_stale(repo: str | None) -> str | None:
    """origin/main's sha when the recorded local red was computed on an older one (the record is stale), else None."""
    rec = local_red()
    if not rec.get("checks"):
        return None
    cur = current_main(repo)
    return cur if cur and cur != rec.get("main") else None


def local_units(repo: str | None, now: float) -> list[RedUnit]:
    """main's own local-checks red (reds/local.json) as red units: one per failing check, run `local`. A record
    computed on an older main is stale: no units (shown as `stale, rechecking`, never RED)."""
    if repo and local_stale(repo):
        return []
    rec = local_red()
    units = []
    for check, c in sorted((rec.get("checks") or {}).items()):
        line = (c.get("lines") or [""])[0]
        s = {"job": check, "kind": "test", "line": line, "sig": signature(LOCAL_FLOW, check, line)}
        run = {"number": "local", "databaseId": f"local-{str(c.get('main'))[:10]}", "headSha": c.get("main"),
               "status": "completed", "conclusion": "failure"}
        units += red_units("?", LOCAL_FLOW, run, [], [s], True, now=now)
    return units
