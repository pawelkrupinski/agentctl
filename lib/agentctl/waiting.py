# agentctl, part `waiting`: the waiting changes' rules: who waits for a red main, applying an entry to a clone, superseding, cancelling, the batch order
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at
from agentctl.core import git
from agentctl.trailers import commit_trailer_values
from agentctl.waitingdir import ChangeRecords
from agentctl.ports import InboxSink, ItemStore, QueueEntry, RunsReader
from agentctl.queueslots import queue_verdict
from agentctl.redland import may_land_on_red
from agentctl.changekind import facts_for
from agentctl.textfiles import append_text


WAITING_HELP = """The processor (one loop of ticks, launchd net.bitcashier.agentctl-waiting) and its queue: every landed change is
an item -- queued, checking, checked, pushing, landed; or waiting while main is red. At green the waiting changes are ONE
batch item: its tip assembled in a check tree (main plus the changes, Fixes-Red first), checked once (pre-push
--fast-only, a fresh sbt server; a stall retried once, then HELD), pushed in one push; a failing batch is bisected and
only the confirmed culprit rejected. No `waiting` branch. Every verdict goes to `agentctl inbox`.

  agentctl land status                          # the changes, the batch, the gate, the processor (hands it the token)
  agentctl land cancel <id>                     # drop a change
  agentctl land hold|release                    # stop / restart taking batches (changes still queue)
  agentctl tick [--once]                        # the processor
  agentctl tick service install|uninstall|status   # it as the launchd agent net.bitcashier.agentctl-waiting
(`waiting run|check|check-batch|await` are internal: the processor's own re-exec and its children; the laptop's launchd
job still starts `waiting run --service` until `agentctl tick service install` is run again.)"""


GATE_UNREAD = "unread"  # gate_reds' member when the gate could not be read: never green, and no Fixes-Red matches it


class UnreadGate(set[str]):
    """gate_reds' answer when the gate could not be read: {GATE_UNREAD} carrying `why` -- the reason travels with the
    answer, never in module state a second caller could overwrite."""

    def __init__(self, why: str) -> None:
        super().__init__({GATE_UNREAD})
        self.why = why


def unread_why(reds: set[str]) -> str:
    """Why the gate was unread, from the answer itself ('' for a read gate, or a set built without a reason)."""
    return reds.why if isinstance(reds, UnreadGate) else ""


def waiting_commits(repo: str, base: str, head: str):
    return git(repo, "rev-list", "--reverse", f"{base}..{head}").split()


# A FIX OF AN OPEN GATE RED NEVER WAITS (2026-11-25, batch #124): the classifier (changekind.py) called a change naming
# #2896 `red fix of 2896 (gate)` -- the red item's names -- while this rule read only the gate's newest runs (#2897,
# #2898) and kept the fix on `waiting` beside a non-fix change: a batch assembles only what may land on red, so the
# fix waited for the green only it could bring (watchdog WR).
def must_wait(repo: str, commits: list[str], reds: set[str], store: Any, *, tick_facts: dict[str, Any], runs: RunsReader,
              production: dict[str, bool], inbox: InboxSink) -> str | None:
    """None when the commits may land on the gate's red (`reds`; or it is green), else why the first that may not waits,
    in words (never empty: a caller reads it as "it must wait"): THE RED-LANDING RULE (redland.may_land_on_red). A
    production commit with no Fixes-Red: naming a red run waits; tools-only and declared fixes go (the hook's rule). A
    red run is one of the gate's (`reds`) or any name of an open gate red in the store."""
    return may_land_on_red(facts_for(reds, store, tick_facts), repo=repo, commits=commits, store=store, runs=runs, production=production, inbox=inbox).wait


def already_landed(st: ItemStore, d: str, e: QueueEntry, via: str | None) -> None:
    """Every commit of the entry is on main already (an earlier entry, or someone, landed it): LANDED, nothing pushed."""
    queue_verdict(st, d, e, "landed", f"LANDED {e['head']} (already on main via {via or 'an equivalent commit'}): "
                                  "nothing left to push", code=0, landed_sha=via, already=True)


def tail_of(out: str, n: int = 25):
    return "\n  ".join([l for l in out.splitlines() if l.strip()][-n:])


def diagnoses_of(repo: str, commits: list[str]) -> set[str]:
    """The run ids/numbers the commits' `Diagnoses-Red:` trailers name (DIAGNOSTICS ARE NO FIX, redmove.py)."""
    out = set()
    for c in commits:
        out |= commit_trailer_values(repo, c, "Diagnoses-Red")
    return out


def batch_order(repo: str, entries: list[QueueEntry], reds: set[str], store: ItemStore, *, tick_facts: dict[str, Any], runs: RunsReader, production: dict[str, bool], inbox: InboxSink) -> list[QueueEntry]:
    """The order a batch is built in: a fix for the current red first, then (main red) what may land while red -- tools
    only, or every commit carrying a Fixes-Red for a red run -- then the rest; by join order within each."""
    facts = facts_for(reds, store, tick_facts)

    def rank(e: QueueEntry) -> int:
        landing = may_land_on_red(facts, e, repo, store=store, runs=runs, production=production, inbox=inbox)  # THE RED-LANDING RULE (redland.py)
        return 2 if not reds or landing.wait else 0 if landing.gate_fix else 1
    return sorted(entries, key=lambda e: (rank(e), e["seq"]))


def note_waiting(st: ItemStore, d: str, log_path: str, head: str, eid: str):
    """The change's `=== waiting` line in its log, and its verdict line `WAITING <head> (entry <id>, n waiting)` (n:
    the waiting entries, it among them, saved yet or not)."""
    n = len({x["id"] for x in ChangeRecords(st, d).waiting()} | {eid})
    append_text(log_path, f"=== waiting {iso_at(st.clock())} {head} as {eid} ({n} waiting)\n")
    return f"WAITING {head} (entry {eid}, {n} waiting)"


