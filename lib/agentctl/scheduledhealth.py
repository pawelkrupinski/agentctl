# agentctl, part `scheduledhealth`: a SCHEDULED workflow that never went green, or went red and stayed red: one owner item each
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass
from typing import Any, Callable, Mapping
from agentctl.answer import Answer
from agentctl.statemachines import ARCHIVE, MACHINES, StaleVersion, StateSpec, TerminalState
from agentctl.ciwhy import decided_runs
from agentctl.clock import Clock
from agentctl.ciruns import CiRuns
from agentctl.forge import RED_CONCLUSIONS
from agentctl.outsideflows import main_scheduled_flows
from agentctl.reduntracked import workflow_ever_green
from agentctl.ports import InboxSink
from agentctl.runexplain import explain_run
from agentctl.timefmt import iso_epoch


# NO SCHEDULED WORKFLOW FAILS UNNOTICED (the owner, 2026-12-05: Live sites, added 11-25, failed every night for ten days
# until a fix named it). A gate workflow's reds have the gate and a gating row's `unproven` until it has been green; a
# red of a workflow that never was green is deliberately untracked (reduntracked.py), which left a scheduled one with
# nobody looking. Two findings, each ONE owner item per workflow (`scheduled_health`, id `<file>#<n>`, key `scheduled:<file>`):
#   never-green  no decided run ever succeeded (GitHub's own success filter, reduntracked.workflow_ever_green) and it has
#                NEVER_GREEN_RUNS decided runs or its first run is over NEVER_GREEN_DAYS days old. Three nightly failures
#                are not a flake and not a first-night teething problem; three days is the bound for a weekly one (its
#                first run is then two in, and a weekly one will not see a third for two weeks).
#   stayed-red   it HAS been green, and its newest STAYED_RED_RUNS decided runs all failed. One bad night and one retry
#                are an ordinary red the red tracker handles (offer, fixer); five in a row is a nightly gone silent for
#                the working week, past what the tracker's fixers brought back.
# A cancelled or skipped run decides nothing (ciwhy.decided_runs). The item clears itself: its workflow's newest decided
# run green, or the finding another kind (then a new item of that kind opens). `agentctl silence scheduled:<file>` mutes it.
SCHEDULED_TRIGGERS = frozenset({"schedule", "repository_dispatch"})  # repository_dispatch: the external scheduler's slot (infra/nix/files/scheduled_dispatch.py)
NEVER_GREEN_RUNS = 3
NEVER_GREEN_DAYS = 3
STAYED_RED_RUNS = 5
NEVER_GREEN, STAYED_RED = "never-green", "stayed-red"
ITEM = "scheduled_health"


MACHINES[ITEM] = {  # open until the workflow's newest run is green again; the deadline only retires a forgotten one
    "open": StateSpec(ARCHIVE, "cleared", ("cleared",)),
    "cleared": StateSpec(ARCHIVE, "cleared", (), terminal=True),
}


@dataclass(frozen=True)
class Finding:
    """One scheduled workflow gone wrong: its kind, the decided runs listed, its first listed run's stamp and its newest failure."""
    name: str
    file: str
    kind: str
    runs: int
    first_run: str
    latest: Mapping[str, Any]


def _kind(decided: list[dict[str, Any]], first: str, ever_green: Answer, now: float) -> str | None:
    """Which finding the decided runs (newest first, the newest red) amount to, or None."""
    if ever_green is Answer.NO:  # none of its runs ever succeeded
        first_at = iso_epoch(first)
        old = first_at is not None and now - first_at > NEVER_GREEN_DAYS * 86400
        return NEVER_GREEN if len(decided) >= NEVER_GREEN_RUNS or old else None
    streak = decided[:STAYED_RED_RUNS]
    return STAYED_RED if len(streak) == STAYED_RED_RUNS and all(r.get("conclusion") in RED_CONCLUSIONS for r in streak) else None


def decide_scheduled(name: str, file: str, runs: list[dict[str, Any]], ever_green: Answer, now: float) -> Finding | None:
    """The finding for one scheduled workflow's runs on main (newest first), or None (green now, too few runs, or its
    ever-green history unread: nothing is said on an unknown). Pure."""
    decided = decided_runs(runs)
    if not decided or decided[0].get("conclusion") not in RED_CONCLUSIONS:
        return None
    first = min((r["createdAt"] for r in runs if r.get("createdAt")), default="")
    kind = _kind(decided, first, ever_green, now)
    return Finding(name, file, kind, len(decided), first, decided[0]) if kind else None


def finding_text(f: Finding, verdict: str) -> str:
    """The owner entry's verdict line: the workflow, since when, how many runs, the latest failure and its ci-why verdict."""
    run = f.latest
    what = (f"NEVER GREEN: scheduled workflow {f.name} ({f.file}) has had {f.runs} decided run(s) since {f.first_run} and none succeeded"
            if f.kind == NEVER_GREEN else
            f"STAYED RED: scheduled workflow {f.name} ({f.file}) has failed its last {STAYED_RED_RUNS}+ runs (first run {f.first_run}, "
            f"{f.runs} decided in the window)")
    return (f"{what}; latest failure #{run.get('number')}: {verdict} -- `agentctl ci-why {run.get('databaseId')}`; "
            f"clears itself on a green run; `agentctl silence scheduled:{f.file} --reason ...` mutes it")


def latest_verdict(o_r: str, run: dict[str, Any]) -> str:
    """The ci-why verdict of one failed run (its first line), or why it could not be read."""
    try:
        lines, _num = explain_run(o_r, run, 0)
    except (Exception, SystemExit) as e:
        return f"ci-why unread ({str(e)[:100]})"
    return next((ln.split("verdict:", 1)[1].strip() for ln in lines if "verdict:" in ln), "no verdict")[:240]


def _open_items(store: Any) -> dict[str, dict[str, Any]]:
    """{file: its open item}."""
    return {it["data"]["file"]: it for it in store.items(ITEM, ["open"])}


def _clear(store: Any, it: dict[str, Any], why: str, now: float) -> str | None:
    try:
        store.transition(ITEM, it["id"], "cleared", it["version"], data={"cleared_at": now, "cleared_why": why},
                         event={"cause": "probe", "severity": "info", "text": f"scheduled workflow {it['data']['name']} {why}"})
    except (StaleVersion, TerminalState):
        return None
    return f"{it['data']['name']}: {why}"


def _open(store: Any, f: Finding, text: str, now: float, inbox: InboxSink) -> str:
    it = store.put_item(ITEM, f"{f.file}#{store.next_seq('scheduled_health_seq')}", "open",
                        {"key": f"scheduled:{f.file}", "file": f.file, "name": f.name, "kind": f.kind, "runs": f.runs,
                         "first_run": f.first_run, "latest_run": f.latest.get("databaseId"), "text": text, "opened_at": now,
                         "opened_by": "scheduledhealth"})
    inbox.write("scheduled", text, [text], [], 1, item=f"{ITEM}:{it['id']}")
    return f"{f.name}: {f.kind}"


def _findings(outside: list[dict[str, Any]], flows: Mapping[str, str], now: float,
              ever_green: Callable[[str, list[dict[str, Any]]], Answer]) -> tuple[dict[str, Finding], set[str]]:
    """({file: finding}, the files whose ever-green history was unread): each scheduled workflow of the snapshot's rows decided."""
    findings: dict[str, Finding] = {}
    unread: set[str] = set()
    for g in outside:
        file, runs = flows.get(g["name"]), g.get("runs") or []
        if not file:
            continue
        green = ever_green(g["name"], runs)
        found = decide_scheduled(g["name"], file, runs, green, now)
        if found:
            findings[file] = found
        elif green is Answer.UNKNOWN:
            unread.add(file)
    return findings, unread


def scheduled_health_pass(store: Any, o_r: str, outside: list[dict[str, Any]] | None, flows: Mapping[str, str], now: float, *,
                          ever_green: Callable[[str, list[dict[str, Any]]], Answer],
                          verdict_of: Callable[[dict[str, Any]], str], inbox: InboxSink) -> list[str]:
    """One look at the scheduled workflows: `outside` is the snapshot's rows (name, runs: the workflows outside the gate
    whose newest decided run is red, with their listed runs; None: the snapshot's list was unread -- nothing opens or
    clears on an unknown), `flows` {scheduled workflow name: file}. Decide each (pure), then clear each item whose finding
    is gone or changed kind (a workflow whose ever-green history was unread keeps its item) and open one owner item per
    new finding. What it did, one line each."""
    if outside is None:
        return []
    findings, unread = _findings(outside, flows, now, ever_green)
    acts = _cleared(store, findings, unread, now)
    still = _open_items(store)
    for file, found in sorted(findings.items()):
        if file not in still:
            acts.append(f"opened {_open(store, found, finding_text(found, verdict_of(dict(found.latest))), now, inbox)}")
    return acts


def _cleared(store: Any, findings: Mapping[str, Finding], unread: set[str], now: float) -> list[str]:
    """Each open item whose finding is gone or changed kind cleared (an item of an unread workflow stays): what was done."""
    acts: list[str] = []
    for file, it in _open_items(store).items():
        found = findings.get(file)
        if file in unread or (found and found.kind == it["data"]["kind"]):
            continue
        line = _clear(store, it, "is no longer failing" if found is None else f"is now {found.kind}", now)
        acts += [f"cleared {line}"] if line else []
    return acts


def scheduled_health_tick(store: Any, o_r: str, snap: Mapping[str, Any] | None, now: float, *, runs: CiRuns, clock: Clock,
                          never_green_at: dict[Any, Any], inbox: InboxSink) -> list[str]:
    """The red tick's pass over the gate snapshot `snap` it already holds (no new listing of runs): the scheduled
    workflows of main, whether each was ever green (the red tracker's own record and GitHub's success filter), and the
    ci-why verdict of a new item's latest failure."""
    outside = None if not snap or snap.get("outside_error") else snap.get("outside") or []
    return scheduled_health_pass(
        store, o_r, outside, main_scheduled_flows(o_r) if outside else {}, now,
        ever_green=lambda name, listed: workflow_ever_green(store, o_r, name, listed, now, ci_runs=runs, clock=clock, never_green_at=never_green_at),
        verdict_of=lambda run: latest_verdict(o_r, run), inbox=inbox)
