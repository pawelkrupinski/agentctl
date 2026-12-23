# agentctl, part `batch`: the batch machine: assembled at the tick, a pre-check, its steps from queued to pushed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.queueknobs import knob_backlog_batch_max
from agentctl.core import print_error
from agentctl.waitingdir import wlog
from agentctl.waiting import batch_order, must_wait
from agentctl.ports import InboxSink, ItemStore, RunsReader


def say_batch(d: str, lines: list[str], said: dict[str, Any], now: float) -> list[str]:
    """The batch tick's lines: every one in processor.log, and in the reconciler's journal when they change (the
    journal had no batch line at all; a repeated `waiting for a check tree` is said once; said: "lines", the lines last said,
    Caches.batch_said)."""
    for x in lines:
        wlog(d, f"tick: {x}", now)
    if lines and lines != said.get("lines"):
        print_error("batch: " + "; ".join(lines))
    said["lines"] = lines or said.get("lines")

    return lines


# BLOCKED BY WHAT MUST WAIT (2026-10-31 06:44-07:50Z). Main #2877 red; the one waiting change named it (Fixes-Red: 2877
# on one commit) but carried a production commit naming no red, so must_wait kept it for green. "A fix waits" sent the
# batch to assembling; assembling built nothing (every change must wait), said nothing, and its deadline set it
# assembling again every 5 min -- and an assembling batch goes first, so three checked changes that could land on red
# waited behind it for over an hour. Now red, a batch assembles only when something in it may land now (batch_ready);
# otherwise it is blocked-red, which holds no solo change, until the gate turns or a change that may go joins.
def batch_ready(repo: str, waiting: list[dict[str, Any]], reds: set[str], st: ItemStore, *, production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> list[dict[str, Any]]:
    """The changes a batch takes now, in batch order: red, only those that may land on red."""
    order = batch_order(repo, waiting, reds, st, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
    return [e for e in order if not reds or not must_wait(repo, e["commits"], reds, st, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
            ][:waiting_batch_max()]


# A WAITING BATCH IS BOUNDED LIKE A BACKLOG BATCH (2026-11-20, the simulated 2026-11-19: with every production change
# joining `waiting` during a long red, the batch at green held 21-31 changes; one failure bisected across all of them and
# the p90 wait from arrival to LANDED doubled). It takes at most BACKLOG_BATCH_MAX waiting changes a round, in batch
# order -- its red pre-check the same ones --; the rest wait for the next round.
def waiting_batch_max() -> int:
    return int(knob_backlog_batch_max())


def batch_row_ids(bt: dict[str, Any] | None, rows: list[dict[str, Any]]) -> set[str]:
    """The change rows the batch carries: its members, and a change that joined one of them (the same worktree: a
    queued change that met a red gate before ONE CHANGE, ONE ITEM, queue_join, became a waiting entry of its own, so
    its item follows that entry)."""
    if not bt:
        return set()
    members = set((bt.get("data") or {}).get("members") or [])
    wts = {r["worktree"] for r in rows if r["id"] in members}
    return {r["id"] for r in rows if r["id"] in members or (r["state"] == "waiting" and r["worktree"] in wts)}


