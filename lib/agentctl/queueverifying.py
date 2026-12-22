# agentctl, part `queueverifying`: the combined-tree verification that pushes first: which entry verifies now, and the one a push waits for
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from collections.abc import Set as AbstractSet
from typing import Any
from agentctl.ports import QueueEntry



# THE OLDEST VERIFICATION PUSHES FIRST (2026-11-16, workermem: fully checked by 09:15, then its combined tree verified
# four times, each ~10 min, each on a main a YOUNGER change had pushed onto meanwhile, until a hook change forced a full
# round; 10 h unlanded). Main moving under a verification sends it round again, so a change verifies until no push
# lands during its verification -- with a steady stream of younger changes, never. While a change verifies (a round
# queued or checking with `verify`, not in an infra backoff), every younger checked change holds its push (a red's fix
# excepted) and the verification takes the next free check tree: it lands after ONE more round, and the younger ones
# verify after it.
def verifying(e: QueueEntry, t: float, waits: AbstractSet[str] = frozenset()) -> bool:
    """Whether entry e is in a combined-tree verification round that can run now: not in an infra backoff, nor -- its
    id in waits (holdgraph.py waiting_on_changes) -- held behind another change (A HELD VERIFICATION HOLDS NOTHING)."""
    return bool(e.get("verify")) and e.get("status") in ("queued", "checking") and not e.get("retry_after", 0) > t \
        and e["id"] not in waits


# A RED FIX'S VERIFICATION IS NEVER THROWN AWAY BY AN ORDINARY PUSH (2026-11-19: 08010c, `Fixes-Red: 6`, verified its
# combined tree 09:34-10:18Z; at 10:11Z ratchet-diff -- queued BEFORE it, so not held by the age rule -- pushed, main
# moved, and the fix verified again until 10:36Z, holding 100213 and 102400 behind it the whole time). A red fix goes
# first (changekind.py PRIORITY): while its verification runs, every ordinary checked change holds its push, older or
# younger. Tests: tests/test_backlog_batch.py PushBatchTest ..._never_pushes_under_a_red_fixs_verification.
def older_verifying(todo: list[QueueEntry], e: QueueEntry, t: float, kinds: dict[str, dict[str, Any]] | None = None,
                    waits: AbstractSet[str] = frozenset()) -> QueueEntry | None:
    """The entry whose combined-tree verification runs now (verifying) and that e's push waits for: one queued before
    e, or a red fix (its kind in kinds, classify_queue) queued at any time; the oldest such, or None. A blocker e's
    cycle_ignore names (holdgraph.py A HOLD CYCLE IS BROKEN) holds it no more."""
    red = lambda o: bool(((kinds or {}).get(o["id"]) or {}).get("red_fix"))
    ignore = set(e.get("cycle_ignore") or [])
    return next((o for o in sorted(todo, key=lambda o: o["seq"])
                 if o["id"] != e["id"] and o["id"] not in ignore and (o["seq"] < e["seq"] or red(o))
                 and verifying(o, t, waits)), None)
