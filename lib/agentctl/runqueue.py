# agentctl, part `runqueue`: the runner queue explained: a queued run that waits only on labels whose every serving runner is up and full, or that no runner serves (the scheduler holds them)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
import json
from agentctl.core import attempt
from agentctl.agewords import fmt_age


def serving_runners(q: dict[str, Any], want: set[str]) -> dict[str, Any] | None:
    """{name: runner} of the queue snapshot's runners whose labels include all of `want`; None when a label cannot be
    read (unknown: never "no runner serves it", which reads as held by the scheduler)."""
    runners = ((q.get("limits") or {}).get("runners") or {}).items()
    return attempt(lambda: {n: r for n, r in runners if want <= set(json.loads(r.get("labels") or "[]"))},
                   None, catch=(ValueError, TypeError))


def slot_usage(q: dict[str, Any], serving: dict[str, Any]) -> tuple[int, int]:
    """(busy slots, capacity) of the `serving` runners in queue snapshot q."""
    cap = sum(int(r.get("capacity") or 0) for r in serving.values())
    return sum(1 for x in q.get("running") or [] if x.get("runner") in serving), cap


def waiting_ahead(waits: list[dict[str, Any]], mine: list[dict[str, Any]], label: str) -> tuple[int, int]:
    """(how many jobs on `label` have waited longer than the run's own, the longest wait) in seconds."""
    waited = [int(w.get("secs") or 0) for w in waits if w.get("label") == label]
    own = max(int(w.get("secs") or 0) for w in mine if w.get("label") == label)
    return sum(1 for x in waited if x > own), max(waited)


def busy_lanes(q: dict[str, Any]) -> str:
    """'<labels> (N busy)' per label set of the queue snapshot's busy runners, most first; 'none busy' when none is."""
    runners = (q.get("limits") or {}).get("runners") or {}
    counts: dict[str, int] = {}
    for x in q.get("running") or []:
        labels = attempt(lambda: ", ".join(sorted(json.loads(runners[x.get("runner")].get("labels") or "[]"))), None,
                         catch=(ValueError, TypeError, KeyError))
        if labels:
            counts[labels] = counts.get(labels, 0) + 1
    return "; ".join(f"{k} ({n} busy)" for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))) or "none busy"


# HELD BY THE SCHEDULER, NOT STUCK (issues 20261121T062146-f20591, 20261123T055604-12805a): ci-runner's movies runners
# are on demand -- its runner scheduler starts one per lane label, highest lane first (movies scripts/ci/lane-policy.tsv)
# and only while the host's CPU and memory (bitcashier first) admit it. A self-hosted job (the snapshot's waiting_jobs
# hold only those) on a label no runner serves at all waits for that scheduler: Tool self-tests #440 2 h on
# movies-measure behind five movies-check runners, Landing check build cache #753 1 h 47 min while the scheduler
# journalled 'STARVED measure ... held by cpu'. Its wait is the scheduler's to explain, not the run's: queued, and the
# line names the lanes that hold the runners. A runner that serves the label but is down is still stuck.
def label_held_says(waits: list[dict[str, Any]], mine: list[dict[str, Any]], label: str, want: set[str], q: dict[str, Any]) -> str:
    """'held by ci-runner's runner scheduler: no runner serves <labels> (M ahead, oldest X); its runners serve ...'."""
    ahead, oldest = waiting_ahead(waits, mine, label)
    return (f"held by ci-runner's runner scheduler: no runner serves {', '.join(sorted(want))} "
            f"({ahead} ahead, oldest {fmt_age(oldest)}); its runners serve {busy_lanes(q)}")


def label_full_says(q: dict[str, Any], waits: list[dict[str, Any]], mine: list[dict[str, Any]], label: str) -> str | None:
    """'<labels> full (busy/cap busy, M ahead, oldest Xm)' when every runner serving `label` is up with all its slots
    busy, label_held_says when no runner serves it (the scheduler holds it), else None (a free slot, a runner down, or
    a label that cannot be read). mine: the run's waiting jobs."""
    want = attempt(lambda: set(json.loads(label)), None, catch=(ValueError, TypeError))
    if want is None:
        return None
    serving = serving_runners(q, want)
    if serving is None:
        return None
    if not serving:
        return label_held_says(waits, mine, label, want, q)
    if not all(r.get("state") == "running" for r in serving.values()):
        return None
    busy, cap = slot_usage(q, serving)
    if busy < cap:
        return None
    ahead, oldest = waiting_ahead(waits, mine, label)
    return f"{', '.join(sorted(want))} full ({busy}/{cap} busy, {ahead} ahead, oldest {fmt_age(oldest)})"


def waiting_jobs(q: dict[str, Any] | None, o_r: Any, number: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(every waiting job of queue snapshot q, those of run #number of o_r)."""
    waits = (q or {}).get("waiting_jobs") or []
    return waits, [w for w in waits if w.get("repo") == o_r and str(w.get("run")) == str(number)] if number is not None else []


def queue_full(o_r: Any, number: Any, q: dict[str, Any] | None) -> str | None:
    """'queued: <label> full (N/N busy, M ahead, oldest Xm)' when run #number of o_r waits only on labels whose every
    serving runner is up with all its slots busy or that no runner serves (held by the scheduler: label_held_says),
    else None (a free slot, a runner down, or nothing known: stuck)."""
    waits, mine = waiting_jobs(q, o_r, number)
    if not mine or q is None:  # the jobs come from the snapshot: none without one
        return None
    says = [label_full_says(q, waits, mine, label) for label in sorted({str(w.get("label")) for w in mine})]
    full = [s for s in says if s is not None]
    return "queued: " + "; ".join(full) if len(full) == len(says) else None
