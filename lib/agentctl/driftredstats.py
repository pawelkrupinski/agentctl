# agentctl, part `driftredstats`: Main's drift reds, counted: per landed change, and how long each took to fix
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Iterable
from agentctl.timefmt import iso_at


# MAIN'S DRIFT ROWS ARE THE DRIFT CHECK NOW (the owner, 2026-12-03: "remove it from landing check"). The batch tip's
# pre-push drift check (50-110 min of landing time) found nothing in the 8 runs since 2026-12-02 (and its outcomes were
# never recorded before), so an identity change lands on its other checks and Main's convergence / Identity takes
# `takes-drift-*` rows judge it after. What that costs is what this counts, from the store's red items (one per red
# episode: the failing jobs, the run's head sha = the landed change, opened_at, and its verified / cleared time):
# reds per landed change, the share fixed, the hours to fix. The numbers before it, from GitHub's runs: 3 red
# takes-drift rows of 527 Identity takes runs on main since 2026-11-08 (11-09 pl, 11-09 uk, 11-11 us), none since; 18 red
# convergence runs on drift rows between 2026-11-01 and 11-11 (the drift-gate crisis), none since 11-11.
DRIFT_JOB = "takes-drift"
FIXED = ("verified", "cleared")


def is_drift_red(red: dict[str, Any]) -> bool:
    """A red on a takes-drift job that is not an infra one (a run that could not decide judged nothing)."""
    data = red.get("data") or {}
    return data.get("kind") != "infra" and any(DRIFT_JOB in j for j in data.get("jobs") or [])


def drift_red_row(red: dict[str, Any], now: float) -> dict[str, Any]:
    """One red episode as a row: its change (the run's head sha), jobs, when opened, and hours to fix (None: still open)."""
    d = red.get("data") or {}
    opened = float(d.get("opened_at") or red["entered_at"])
    ended = red["entered_at"] if red["state"] in FIXED else None
    return {"sha": str((d.get("last_run") or {}).get("headSha") or ""), "state": red["state"],
            "jobs": [j for j in d.get("jobs") or [] if DRIFT_JOB in j], "opened_at": opened,
            "hours_to_fix": hours_between(opened, ended), "open_hours": hours_between(opened, now if ended is None else None)}


def hours_between(opened: float, ended: float | None) -> float | None:
    return None if ended is None else max(0.0, ended - opened) / 3600.0


def drift_reds(reds: Iterable[dict[str, Any]], since: float, now: float) -> list[dict[str, Any]]:
    """The red episodes on a takes-drift job (not an infra one: a run that could not decide judged nothing), opened
    after `since`, oldest first."""
    rows = [drift_red_row(r, now) for r in reds if is_drift_red(r)]
    return sorted((r for r in rows if r["opened_at"] >= since), key=lambda r: r["opened_at"])


def drift_report(reds: Iterable[dict[str, Any]], since: float, now: float) -> dict[str, Any]:
    """Main's drift reds over a window: how many, how many landed changes, how many fixed, the hours to fix."""
    rows = drift_reds(reds, since, now)
    fixes = sorted(r["hours_to_fix"] for r in rows if r["hours_to_fix"] is not None)
    return {"reds": len(rows), "changes": len({r["sha"] for r in rows if r["sha"]}), "fixed": len(fixes),
            "open": len(rows) - len(fixes), "median_hours_to_fix": fixes[len(fixes) // 2] if fixes else None,
            "max_hours_to_fix": fixes[-1] if fixes else None, "rows": rows}


def drift_lines(rep: dict[str, Any]) -> list[str]:
    """The report as text: the counts, then a line per red."""
    med = rep["median_hours_to_fix"]
    head = (f"main's drift reds: {rep['reds']} on {rep['changes']} landed change(s), {rep['fixed']} fixed, {rep['open']} open"
            + ("" if med is None else f"; hours to fix: median {med:.1f}, max {rep['max_hours_to_fix']:.1f}"))
    return [head] + [f"  {r['state']:<9} {r['sha'][:10]}  {iso_at(r['opened_at'])}  " + (
        f"fixed in {r['hours_to_fix']:.1f} h" if r["hours_to_fix"] is not None else f"open {r['open_hours']:.1f} h") +
        f"  {', '.join(r['jobs'])}" for r in rep["rows"]]


def drift_tsv(rep: dict[str, Any]) -> str:
    """One row a red: sha, state, opened, hours to fix (empty while open), jobs."""
    return "".join("\t".join((r["sha"], r["state"], iso_at(r["opened_at"]),
                              "" if r["hours_to_fix"] is None else f"{r['hours_to_fix']:.2f}", ";".join(r["jobs"]))) + "\n"
                   for r in rep["rows"])

