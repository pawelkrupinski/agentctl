# agentctl, part `batchprecheck`: the red pre-check of a waiting batch: the members checked as one while the gate is red, and whether it still stands
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git, remote
from agentctl.batchitem import batch_move
from agentctl.queueslots import check_tree, check_tree_slot
from agentctl.waiting import batch_order, must_wait
from agentctl.batch import waiting_batch_max
from agentctl.batchexecutor import spawn_batch_executor
from agentctl.batchtree import assemble
from agentctl.ports import InboxSink, Item, LeaseSet, QueueStore, RunsReader
from agentctl.holdforgreen import gate_fix_in_flight, gate_fix_landed_since


# THE BATCH IS THE MECHANISM (the owner, 2026-11-20: "batching waiting changes ... structurally, not just now"). While
# the gate is red each production change that must wait is still checked on its own, in parallel in the free check
# trees (its `--checks-only`), and joins `waiting`; the waiting batch -- blocked by the red -- then PRE-CHECKS every
# waiting change as ONE tree on the current main: assembled in batch order (one that no longer applies rejected alone,
# a generated file merged), checked once with `--checks-only` over the union of their areas (depth `red`), a failure
# bisected (the culprit rejected when the failure is its own; one failing only where main fails rejects nobody), and
# the verdict kept on the batch (`prechecked`: its members, base and tip) and on each member. It pre-checks again
# whenever its membership changes or the gate's fix lands under it, never while that fix is in flight (holdforgreen.py
# CHECKED, HOLDING FOR GREEN); main moving otherwise while red is judged once, at green. At green the batch, at most
# BACKLOG_BATCH_MAX changes, is assembled on the new main and lands in ONE push (green_batch_depth): its members exactly
# the pre-checked ones and main's move since read by none of their checks (MINIMAL RECHECKS, queuerecheck.py read_overlap) ->
# no check again; else the fast check of the combined tree, as before. Measured (the simulator over 2026-11-18..20's
# arrivals, 20 seeds a day, real round lengths): joining `waiting` unchecked instead, the batch's one tree doing every
# change's check, cut check time 8% but put the p90 wait at 274 ticks against 158 (the red's idle trees went unused);
# checked alone first, then pre-checked as one: p90 100. A red fix keeps its lane (2026-11-17..20: a red fix landed
# in a median 14 min, a batch member in 56).
def precheck_stands(it: Item, order: list[dict[str, Any]]) -> bool:
    """AGAIN ONLY WHEN ITS MEMBERS CHANGE: main moving while red (a tools-only change) is judged once, at green, by
    MINIMAL RECHECKS -- pre-checking again on every move cost the simulated 2026-11-18..20 ~20% more check time; the
    gate's fix landing is the exception (precheck_base, holdforgreen.py). A pre-check that failed as it is stands too:
    changes must come or go."""
    ids = [e["id"] for e in order]
    return (it["data"].get("prechecked") or {}).get("members") == ids \
        or (it["data"].get("precheck_failed") or [None])[1:] == ids


def precheck_base(it: Item) -> str | None:
    """The main the batch's last pre-check (passed or failed) ran on, else None."""
    return (it["data"].get("prechecked") or {}).get("base") or (it["data"].get("precheck_failed") or [None])[0]


def red_precheck(repo: str, d: str, st: QueueStore, it: Item, waiting: list[dict[str, Any]], reds: set[str], *, production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> list[str]:
    """The blocked-red waiting batch's step: pre-check every waiting change as one tree when its membership changed
    since the last pre-check, or the gate's fix landed under it, and a check tree is free (THE BATCH IS THE MECHANISM,
    above) -- never while the gate's fix is in flight: the changes are checked on what they will be pushed onto
    (holdforgreen.py CHECKED, HOLDING FOR GREEN)."""
    order = [e for e in batch_order(repo, waiting, reds, st, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox) if must_wait(repo, e["commits"], reds, st, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)][:waiting_batch_max()]
    if not order:
        return []
    if precheck_stands(it, order) and not gate_fix_landed_since(repo, st, precheck_base(it), reds, runs=runs,
                                                                tick_facts=tick_facts, inbox=inbox):
        return []
    fix = gate_fix_in_flight(repo, d, st, reds, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
    if fix:
        return [f"batch {it['id']}: its red pre-check waits for the gate's fix in flight, {fix['id']} ({fix['status']}): "
                "the changes holding for green are checked on what they will be pushed onto"]
    slot = check_tree_slot(st, repo, d, leases=leases)
    if not slot:
        return [f"batch {it['id']}: its red pre-check waits for a check tree"]
    i, h = slot
    try:
        git(repo, "fetch", "--quiet", remote(), "main", check=False)
        base = git(repo, "rev-parse", f"{remote()}/main").strip()
        tree = check_tree(repo, i, base)
        kept = assemble(st, repo, d, tree, order, base)
        tip = git(tree, "rev-parse", "HEAD").strip()
    finally:
        h.release()
    if not kept:
        return [f"batch {it['id']}: nothing to pre-check"]
    batch_move(st, it, "checking", {"members": [e["id"] for e in kept], "tip": tip, "base": base, "tree": i,
                                    "cls": "check", "depth": "red"},
               text=f"batch {it['id']}: pre-checking {len(kept)} waiting change(s) as one at {tip[:10]} on {base[:10]} "
                    "while main is red")
    spawn_batch_executor(repo, d, it["id"])
    return [f"batch {it['id']}: red pre-check of {len(kept)} change(s) at {tip[:10]}"]
