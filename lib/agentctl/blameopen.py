# agentctl, part `blameopen`: a red's blame opened: the one commit that can have turned it (culprit_of), its kind (a drift, a test) and the hint its failing lines give
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from typing import Any, Callable, Collection
from agentctl.core import git, remote
from agentctl.workflows import job_inner
from agentctl.gitrepo import commit_known, is_ancestor
from agentctl.trailers import commit_trailer_values
from agentctl.repos import RED_PRIMARY
from agentctl.ports import ItemStore, Job, Run
from agentctl.ciwhy import decided_runs, is_decided, streak_runs
from agentctl.lander import commit_keys
from agentctl.landerindex import lander_index, lander_of_commit, lander_records


def culprit_of(repo: str | None, u: dict[str, Any]) -> str | None:
    """The commit that turned this red, when one alone can have: the only commit between the last green run's head and
    the first red run's head of the streak. None when unknown, and when that commit carries `Fixes-Red:`: A RED'S FIX
    IS NO CULPRIT (2026-12-05: Tool self-tests #876 failed on a flake right after blame's revert 88e17b2fe7 landed, and
    the revert fallback queued a revert of that revert, re-applying the change that broke Main #3353)."""
    runs = u.get("runs") or []
    decided = decided_runs(runs)
    streak = streak_runs(runs)
    if not repo or not streak or len(decided) <= len(streak):
        return None
    first, green = streak[-1], decided[len(streak)]
    if green.get("conclusion") != "success":
        return None
    r = git(repo, "rev-list", f"{green.get('headSha')}..{first.get('headSha')}", check=False)
    shas = r.stdout.split() if r.returncode == 0 else []
    return shas[0] if len(shas) == 1 and not commit_trailer_values(repo, shas[0], "Fixes-Red") else None


PATHISH = re.compile(r"(?:\./)?((?:[\w.-]+/)+[\w.-]+)")


BLAME_RANGE_MAX = 200            # commits a red's range may hold to be searched at all


CONVERGENCE_FLOWS = {"Identity model convergence", "Identity takes"}  # the drift rows moved to Identity takes (2026-11-08)


# A drift row's job name as GitHub lists it: `leg (united-kingdom) / takes-drift-2 (united-kingdom)` (a reusable call's
# inner job, prefixed by its caller), or bare `takes-drift-2 (united-kingdom)` -- read like movies'
# scripts/ci/convergence_reuse.py jobs_by_name (the inner name after ` / `). 2026-11-01: `^takes-drift` missed the
# prefixed name, #629's kind came out None, and #628's green on the parent (OTHER rotating seeds) was taken as a pass.
# 2026-12-03: one `takes-drift (<country>)` row a country (movies' drift_seeds.py), the `-<n>` rows before it.
DRIFT_JOB = re.compile(r"^takes-drift(?:-\d+)? \(")
# THE ROTATING SEED GROUPS (movies 2026-12-03, scripts/ci/drift_seeds.py GROUPS): a country's `takes-drift (<country>)`
# row replays one of DRIFT_GROUPS seed groups a run, the next group after a green, the same after a red. A green run of
# the row may thus have replayed ANOTHER group than the red's: the red's seeds last passed at the DRIFT_GROUPS-th newest
# green run that ran the row (or nearer, never further: a run replaying every group counts once, conservatively).
DRIFT_GROUPS = 2
ROTATING_DRIFT_JOB = re.compile(r"^takes-drift \(")


BOT_AUTHOR = re.compile(r"dependabot|renovate|scala-steward|github-actions\[bot\]", re.I)


TEST_TOKEN = re.compile(r"\b([A-Z][A-Za-z0-9]+(?:Spec|Test|Tests|Suite|IT))\b")


# -- 2. the culprit
def _failure_tokens(d: dict[str, Any]) -> set[str]:
    """The test and file names the red's line and jobs mention (longer than 3 characters)."""
    line = " ".join([str(d.get("line") or "")] + [str(j) for j in d.get("jobs") or []])
    toks = set(TEST_TOKEN.findall(line)) | {os.path.basename(p) for p in PATHISH.findall(line)}
    toks = {t for t in toks if len(t) > 3}
    return toks


def _group_files(repo: str, g: dict[str, Any]) -> list[str]:
    """The files the group's commits touch; [] when git cannot say."""
    r = git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", *g["commits"], check=False)
    return r.stdout.split() if r.returncode == 0 else []


def blame_hint(repo: str, groups: list[dict[str, Any]], d: dict[str, Any]) -> int | None:
    """The one change whose files the failing test or step names (its Spec/Test class, a path in its first line), or
    None: the boundary the search probes first."""
    toks = _failure_tokens(d)
    if not toks:
        return None
    hit = []
    for i, g in enumerate(groups):
        files = _group_files(repo, g)
        if any(t in f for t in toks for f in files):
            hit.append(i)
    return hit[0] if len(hit) == 1 else None


def is_drift_job(name: str) -> bool:
    return bool(DRIFT_JOB.match(job_inner(name)))


def blame_kind(o_r: str, d: dict[str, Any]) -> str | None:
    """How a boundary is judged on CI: `drift` (the convergence drift rows, re-run with the red run's own seeds),
    `checks` (movies: the boundary's tree through precommit-check.yml), `run` (another repo: no CI probe, so its
    culprit is undetermined -- a decided run before the red judged older inputs, blame.py), or None (no CI check
    repeats this red: a convergence leg other than drift, whose pinned pair rotates nightly)."""
    jobs = [str(j) for j in d.get("jobs") or [d.get("job")] if j]
    if d.get("workflow") in CONVERGENCE_FLOWS:
        return "drift" if jobs and all(is_drift_job(j) for j in jobs) else None
    return "checks" if o_r == RED_PRIMARY else "run"


# THE DEBOUNCED DRIFT ROWS (movies 2026-12-03, identity-no-drift.md "The drift legs' cost"): Identity takes on main
# leaves its takes-drift rows out of a run within 30 minutes of a green drift run, so a run that decided
# may never have run the red's drift row. Such a run is no boundary of the red's range: its green says nothing of the row, and its red is another check's. The red's range runs from the newest run
# that RAN the row and passed, over every commit the left-out runs covered.
DRIFT_BOUNDARY_READS = 12  # the decided runs whose jobs are read for the newest that ran the red's row


def ran_row(jobs: list[Job] | None, rows: Collection[str]) -> bool:
    """Whether a run's `jobs` hold one of the drift `rows` (inner names) run to a verdict."""
    return any(job_inner(str(j.get("name") or "")) in rows and j.get("conclusion") in ("success", "failure", "timed_out")
               for j in jobs or [])


def drift_judged_runs(o_r: str, ob: dict[str, Any], run_jobs: Callable[[str, Any], list[Job]] | None) -> list[Run]:
    """ob's runs (newest first) for a drift red, less every decided run that did not run the red's own drift row --
    up to the newest green run that did -- the DRIFT_GROUPS-th for a rotating `takes-drift (<country>)` row, whose nearer
    greens may have replayed another seed group (run_jobs(o_r, run id) reads a run's jobs). Past DRIFT_BOUNDARY_READS reads with
    no such green run the list ends there: no green boundary, so no blame (never one from a run that judged nothing).
    Any other red's runs are ob's own."""
    runs = ob.get("runs_list") or []
    if run_jobs is None or blame_kind(o_r, ob) != "drift":
        return runs
    rows = {job_inner(str(j)) for j in ob.get("jobs") or [ob.get("job")] if j}
    greens = DRIFT_GROUPS if any(ROTATING_DRIFT_JOB.match(r) for r in rows) else 1
    return until_green_that_ran(runs, lambda r: ran_row(run_jobs(o_r, r.get("databaseId")), rows), greens)


def within_reads(runs: list[Run]) -> list[Run]:
    """runs up to (not including) the decided run past DRIFT_BOUNDARY_READS decided ones."""
    seen = 0
    for i, r in enumerate(runs):
        seen += is_decided(r)
        if seen > DRIFT_BOUNDARY_READS:
            return runs[:i]
    return runs


def until_green_that_ran(runs: list[Run], ran: Callable[[Run], bool], greens: int = 1) -> list[Run]:
    """runs (newest first) less every decided run for which ran(run) is false, ending at the `greens`-th newest green
    run that ran (the greens before it left out too: a rotating row's green on another seed group is no boundary; the
    rest of the list follows it whole); past DRIFT_BOUNDARY_READS decided runs the list ends where it is."""
    kept = []
    window = within_reads(runs)
    for i, r in enumerate(window):
        if is_decided(r) and not ran(r):
            continue
        if r.get("conclusion") == "success":
            greens -= 1
            if greens <= 0:
                return kept + [r] + runs[i + 1:]
            continue
        kept.append(r)
    return kept


class NoBlame(Exception):
    """A red whose culprit search is not opened: its message is why (blame_open's `why`)."""


def blame_eligible(repo: str | None, ob: dict[str, Any]) -> str:
    """The clone of a gate test red; raises NoBlame unless the red is one and its clone is here."""
    if ob.get("kind") != "test" or ob.get("red_kind") != "gate":
        raise NoBlame("only a gate test red is blamed (infra, flakes and outside reds never)")
    if not repo:
        raise NoBlame("no clone here to read its range")
    return repo


def streak_boundary(ob: dict[str, Any]) -> tuple[list[Run], list[Run], Run]:
    """(decided runs, the red streak, the green run before it) of the red's workflow runs. Raises NoBlame."""
    runs = ob.get("runs_list") or []
    decided = decided_runs(runs)
    streak = streak_runs(runs)
    if not streak or len(decided) <= len(streak) or decided[len(streak)].get("conclusion") != "success":
        raise NoBlame("no green run before the red streak")
    return decided, streak, decided[len(streak)]


def blame_range(repo: str, base: str | None, head: str | None) -> None:
    """Raises NoBlame unless the range base..head can be read in the clone (fetching main once when head is missing)."""
    if not base or not head or not commit_known(repo, head):
        git(repo, "fetch", "--quiet", remote(), "main", check=False)
    if not base or not head or not commit_known(repo, head) \
            or not is_ancestor(repo, base, head):
        raise NoBlame(f"the range {str(base)[:10]}..{str(head)[:10]} cannot be read here")


def blame_range_keys(repo: str, base: str | None, head: str | None) -> list[dict[str, Any]]:
    """The range's commits (commit_keys). Raises NoBlame when it holds none or more than BLAME_RANGE_MAX."""
    keys = commit_keys(repo, base, head)
    if not keys:
        raise NoBlame("no commit between the green run and the red one")
    if len(keys) > BLAME_RANGE_MAX:
        raise NoBlame(f"{len(keys)} commits in its range")
    return keys


def blame_group(repo: str, rec: dict[str, Any] | None, k: dict[str, Any]) -> dict[str, Any]:
    """A new group of the landed change `rec` (None: no record) whose first commit is `k`."""
    au = git(repo, "log", "-1", "--format=%an <%ae>", k["sha"], check=False).stdout.strip()
    return {"change": rec["change"] if rec else None, "commits": [k["sha"]], "lander": (rec or {}).get("lander"),
            "worktree": (rec or {}).get("worktree") or ((rec or {}).get("lander") or {}).get("worktree"),
            "author": au, "bot": bool(BOT_AUTHOR.search(au)), "subject": k.get("subject")}


def blame_groups(store: ItemStore, repo: str, o_r: str, keys: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The range's commits grouped by the change that landed them (consecutive commits of one change are one group)."""
    idx = lander_index(lander_records(store, o_r))
    groups: list[Any] = []
    for k in keys:
        rec = lander_of_commit(idx, k)
        cid = rec["change"] if rec else None
        if groups and cid and groups[-1]["change"] == cid:
            groups[-1]["commits"].append(k["sha"])
        else:
            groups.append(blame_group(repo, rec, k))
        groups[-1]["end"] = k["sha"]
    return groups


def blame_open(store: ItemStore, repo: str | None, o_r: str, ob: dict[str, Any], t: float) -> dict[str, Any]:
    """The red's culprit search, opened with the red (`blame` in its data): {state: none|probing, ...}."""
    try:
        clone = blame_eligible(repo, ob)
        _decided, streak, green = streak_boundary(ob)
        first = streak[-1]
        base, head = green.get("headSha"), first.get("headSha")
        blame_range(clone, base, head)
        groups = blame_groups(store, clone, o_r, blame_range_keys(clone, base, head))
    except NoBlame as why:
        return {"state": "none", "why": str(why)}
    return {"state": "probing", "base": base, "head": head, "groups": groups, "lo": None, "hi": len(groups),
            "probes": [], "kind": blame_kind(o_r, ob), "since": t,
            "run": {"number": first.get("number"), "databaseId": first.get("databaseId")},
            "hint": blame_hint(clone, groups, ob)}


