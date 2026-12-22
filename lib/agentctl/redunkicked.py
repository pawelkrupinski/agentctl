# agentctl, part `redunkicked`: a suite's kick that is overdue: the push that should have started it and the red it is
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
from typing import Any
from agentctl.procrunner import process_runner
from agentctl.clock import wall_epoch
from agentctl.timefmt import parse_time
from agentctl.redknobs import knob_unkicked_after
from agentctl.core import attempt, git, remote
from agentctl.agewords import fmt_age
from agentctl.gitrepo import commit_known, commit_time
from agentctl.redrecord import red_key
from agentctl.redunits import red_obs_of_units
from agentctl.ports import RedUnit, Run, Snapshot


# (suite, its paths, their matcher, who dispatches it): Main kicks the convergence when the paths change, and the
# convergence's preflight dispatches Identity takes (its takes rows, split out 2026-11-08) under the same condition
CONVERGENCE_PATHS = (".github/convergence-paths.txt", ".github/actions/changed-paths/matches.sh")


UNKICKED = {"pawelkrupinski/movies": [("Identity model convergence", *CONVERGENCE_PATHS, "Main's kick-convergence"),
                                      ("Identity takes", *CONVERGENCE_PATHS, "convergence's preflight")]}


def convergence_relevant(repo: str, base: str, head: str, paths_file: str, matcher: str):
    """True / False: does base..head touch a path that can change the suite's verdict (main's own list and matcher)?
    None when it cannot be told here."""
    import tempfile
    d = git(repo, "diff", "--name-only", base, head, check=False)
    if d.returncode != 0:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        files: dict[str, str] = {}
        for name, path in (("paths", paths_file), ("matcher", matcher)):
            r = git(repo, "show", f"{head}:{path}", check=False)
            if r.returncode != 0:
                return None
            files[name] = os.path.join(tmp, name)
            with open(files[name], "w") as f:
                f.write(r.stdout)
        try:
            r = process_runner().run(["bash", files["matcher"], files["paths"]], input=d.stdout, capture_output=True, text=True,
                               timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
    out = r.stdout.strip()
    return True if out == "true" else False if out == "false" else None


def unkicked_obs(o_r: str, repo: str, snap: Snapshot, now_: float | None = None) -> dict[str, Any]:
    """THE MISSING RUN IS A RED (2026-10-28: main had no convergence run for six hours while its kick diffed against a
    measurement's run): origin/main's head, when it touches the suite's paths since the suite's newest MAIN run and is
    older than UNKICKED_AFTER, with no main run of the suite started since it, is an infra red until one runs. Each
    suite of UNKICKED is judged alone."""
    units: list[RedUnit] = []
    for spec in UNKICKED.get(o_r) or []:
        u = unkicked_unit(repo, snap, now_, *spec)
        if u:
            units.append(u)
    return red_obs_of_units(units) if units else {}


def unkicked_push(repo: str) -> tuple[str, float] | None:
    """(origin/main's head, its commit time) in this clone, or None when either cannot be read."""
    head = git(repo, "rev-parse", f"refs/remotes/{remote()}/main", check=False).stdout.strip()
    ct = commit_time(repo, head) if head else None
    return (head, ct) if head and ct is not None else None


def touches_suite_paths(repo: str, base: str | None, head: str, paths_file: str, matcher: str) -> bool:
    """Is `base` (the suite's newest main run's commit, known in this clone) .. head a change to the suite's paths?"""
    return bool(base) and commit_known(repo, base) \
        and convergence_relevant(repo, base, head, paths_file, matcher) is True


def kick_overdue(newest: dict[str, Any], ct: float, t: float) -> bool:
    """Is the push (commit time ct) older than UNKICKED_AFTER at `t` with no run of the suite since: its newest run
    `newest` was created before the push (an unreadable creation time: nothing to judge)?"""
    if t - ct < knob_unkicked_after():
        return False
    created = newest.get("createdAt")
    if not isinstance(created, str):
        return False
    return not attempt(lambda: parse_time(created).timestamp() >= ct, True,
                       catch=(ValueError, TypeError, AttributeError))


def suite_runs(snap: Snapshot, name: str) -> list[Run]:
    """The snapshot's runs on main of gate workflow `name`, newest first."""
    return next((g.get("runs") or [] for g in snap.get("gate") or [] if g["name"] == name), [])


def unkicked_unit(repo: str, snap: Snapshot, now_: float | None, name: str, paths_file: str, matcher: str,
                  kicker: str) -> RedUnit | None:
    """unkicked_obs's red unit for one suite, or None."""
    runs = suite_runs(snap, name) if repo and snap else []
    pushed = unkicked_push(repo) if runs else None
    t = now_ if now_ is not None else wall_epoch()  # against a commit time
    if not pushed or not kick_overdue(runs[0], pushed[1], t):
        return None
    head, ct = pushed
    newest = runs[0]
    if not touches_suite_paths(repo, newest.get("headSha"), head, paths_file, matcher):
        return None
    return unkicked_red(name, kicker, head, newest, t - ct)


def unkicked_red(name: str, kicker: str, head: str, newest: dict[str, Any], age: float) -> dict[str, Any]:
    """The red unit of suite `name` not kicked: origin/main's `head` is `age` seconds old and `newest` is its newest run."""
    return {"key": red_key(name, "kick", "convergence not kicked"), "workflow": name, "job": "kick", "kind": "infra",
            "red_kind": "stuck-run", "gate": True,
            "line": f"no {name} run on main for {head[:10]} ({fmt_age(age)} after it; the newest is "
                    f"#{newest.get('number')} on {str(newest.get('headSha'))[:10]}): {kicker} did not dispatch it",
            "run": {"number": f"unkicked-{head[:10]}", "databaseId": None, "headSha": head}, "runs": [], "names": set()}
