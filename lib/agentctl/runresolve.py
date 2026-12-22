# agentctl, part `runresolve`: which run on main a ci-why or red target names: a run number or id, listed or viewed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import attempt, print_error
from agentctl.forge import RED_CONCLUSIONS, RUN_FIELDS, gh_json, run_id_of_number
from agentctl.redrepos import red_gate_flows
from agentctl.ports import Run, RunsReader


# A RUN NUMBER IS WHAT EVERY RED PRINTS (issue 20261031T085600-c1cbf8: `ci-why 2939` for red Main #2939 explained run
# id 2939, another run). GitHub's run ids are ten digits and more; a run number is a workflow's own count. So a target
# below RUN_ID_MIN is a run NUMBER, resolved on main -- the gate's workflows first, then a red run -- and the others
# that carry it are named; anything larger is a run id.
RUN_ID_MIN = 10 ** 8


def paged_to_number(o_r: str, wfile: str, n: int | str, *, runs: RunsReader) -> list[Run]:
    """The runs of workflow file wfile on main paged to where run number n sits ([] when it is 1000+ back or newer)."""
    # listing: the newest one, then paged to where #n sits; a number further back is none of these
    newest = runs.main_runs(o_r, wfile, limit=1)
    gap = int(newest[0]["number"]) - int(n) if newest else -1
    return runs.main_runs(o_r, wfile, limit=min(1000, gap + 50)) if 0 <= gap < 1000 else []


def runs_of_number(o_r: str, n: int | str, *, runs: RunsReader) -> list[Run]:
    """The runs on main whose run NUMBER is n, newest list first: the newest 200 on main, else each gate workflow's
    run list paged to where #n sits (a workflow's numbers count down its list)."""
    n = str(n)
    seen: set[Any] = set()
    hits: list[Run] = []

    def take(runs: list[Run] | None) -> None:
        for r in runs or []:
            if str(r.get("number")) == n and r.get("databaseId") not in seen:
                seen.add(r.get("databaseId"))
                hits.append(r)
    # listing: a run number's hits in the newest 200; each gate workflow not hit is asked on its own below
    attempt(lambda: take(runs.recent_main(o_r, 200)),
            None, catch=(Exception, SystemExit), what="ci-why: could not list main's runs")
    for name, wfile in red_gate_flows(o_r):
        if not any(r.get("workflowName") == name for r in hits):
            attempt(lambda: take(paged_to_number(o_r, wfile, n, runs=runs)), None,
                    catch=(Exception, SystemExit, ValueError, KeyError))
    gate = {g for g, _ in red_gate_flows(o_r)}
    return sorted(hits, key=lambda r: (r.get("workflowName") not in gate, r.get("conclusion") not in RED_CONCLUSIONS))


def run_target(o_r: str, target: int | str, *, runs: RunsReader) -> tuple[Any, list[str]]:
    """(run id, [lines saying how it was read]) of ci-why's target: a run id, or a run NUMBER (above)."""
    t = str(target).lstrip("#")
    if int(t) >= RUN_ID_MIN:
        return t, []
    hits = runs_of_number(o_r, t, runs=runs)
    if not hits:  # no run carries that number: an id, as ever (a short id is a test's, or another forge's)
        return t, [f"no run on main numbered #{t} among the newest: read as a run id"]
    r, others = hits[0], hits[1:]
    said = [f"#{t} is {r.get('workflowName')} #{t}, run id {r['databaseId']} (a run NUMBER: the id is the number in "
            f"its URL)"]
    if others:
        said.append("#" + t + " also numbers: " + ", ".join(f"{o.get('workflowName')} (run id {o['databaseId']})"
                                                        for o in others[:5]) + " -- `agentctl ci-why <run id>`")
    return r["databaseId"], said


def run_in_lists(o_r: str, n: str, *, runs: RunsReader) -> tuple[str, Run] | None:
    """(workflow, run) of a known run of the repository's main a number or id names, else None."""
    known = [(name, r) for name, listed in runs.main_runs_of(o_r).lists() for r in listed]
    for key in ("number", "databaseId"):  # a run NUMBER first (the repo's convention), an id only failing that
        found = next(((name, r) for name, r in known if str(r.get(key)) == n), None)
        if found:
            return found
    return None


def run_listed_or_viewed(o_r: str, n: str, *, runs: RunsReader) -> Run:
    """The run on main a number or id names: from the newest 200, else by its id, else viewed."""
    # listing: a number not in the newest 200 falls back to its run id (run_id_of_number), then says unknown
    listed = runs.recent_main(o_r, 200)
    r = next((r for r in listed if str(r.get("number")) == n), None)
    if r is None:
        rid = run_id_of_number(o_r, n) if n.isdigit() else None
        r = next((r for r in listed if str(r.get("databaseId")) == str(rid or n)), None)
        if r is None:
            r = gh_json(o_r, "run", "view", str(rid or n), "--json", RUN_FIELDS)
    return r


def resolve_run(o_r: str, n: int | str | None, *, runs: RunsReader) -> tuple[str | None, Run | None]:
    """(workflow, run) of the run on main a number or id names, else (None, None)."""
    n = str(n).lstrip("#")
    known = run_in_lists(o_r, n, runs=runs)
    if known:
        return known
    try:
        r = run_listed_or_viewed(o_r, n, runs=runs)
        return r.get("workflowName"), r
    except (Exception, SystemExit) as e:
        print_error(f"red: could not look up run {n} ({str(e)[:120]}): claimed by its number only")
        return None, None
