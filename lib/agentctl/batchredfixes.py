# agentctl, part `batchredfixes`: a red fix is never a batch member, at green too: released back to the queue, or told what holds it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from contextlib import suppress
from typing import Any
from agentctl.statemachines import StaleVersion, machine_state
from agentctl.timefmt import iso_at
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.queueslots import set_change
from agentctl.changekind import classify_change, facts_for, kind_text
from agentctl.waiting import must_wait


# A RED FIX IS NEVER A BATCH MEMBER, AT GREEN TOO (2026-11-20; the simulator gate's chaos-19-t1, and five more chaos seeds
# of a wider sweep: a fix of a red OUTSIDE the gate waited on `waiting` while the gate was red -- its other production
# commits name no gate red -- and at green the waiting batch took it with the rest, so it waited for their combined
# check). At green, before a new waiting batch forms, each waiting change that fixes an open red goes back to the queue,
# where it goes first, alone, in the red-fix tree (A FIX OF ANY OPEN RED GOES FIRST, changekind.py).
#
# WR SELF-HEALS (the owner, 2026-11-25, batch #124: a fix naming #2896 waited for the green of the open red #2898 for
# hours, WR said so, nobody acted): the same release runs while the gate is RED, for each waiting change the store's open
# red names (its episode: changekind.py queue_facts) whose commits must_wait no longer holds -- it goes back to the queue,
# first and alone, and a batch is left to the changes that may wait. One the rule still holds is told what holds it
# (`wait_rule` on its item: WR and the liveness line print it), the one escalation left.
def release_red_fixes(repo: Any, d: Any, st: Any, reds: Any, waiting: Any, t: float, *, clock: TimeSource, identity_known: dict[Any, Any],
                      production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> list[str]:
    facts = facts_for(reds, st, tick_facts)
    out = []
    for e in waiting:
        k = classify_change(e, facts, t, clock=clock, identity_known=identity_known, production=production, runs=runs, inbox=inbox)
        if not k["red_fix"]:
            continue
        why = must_wait(repo, e["commits"], reds, st, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox) if reds else None
        if why:
            note_wait_rule(st, e, why)
            continue
        text = "main is green" if not reds else "the open red names it, so it never waits for green"
        set_change(st, d, e, "queued", cause="gate-red", data={"wait_rule": None},
                   event={"text": f"{e['id']}: {text} -- a fix of an open red ({kind_text(k)}) "
                                  "is checked alone and first, never a batch member", "severity": "info"},
                   waiting_released=iso_at(t))
        out.append(e["id"])
    return out


def note_wait_rule(st: Any, e: dict[str, Any], why: str) -> None:
    """The rule holding waiting change e, on its item (once per wording); a moved item is read again by the next tick."""
    it = st.item("change", e["id"])
    if it and (it.get("data") or {}).get("wait_rule") != why and not machine_state("change", it["state"]).terminal:
        with suppress(StaleVersion):
            st.update_item("change", e["id"], it["version"], {"wait_rule": why})
