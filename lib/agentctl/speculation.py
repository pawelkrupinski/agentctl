# agentctl, part `speculation`: a held checked change verified SPECULATIVELY on the tip of the batch it waits for: when to start one, and what it stands for once the batch lands
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Literal


# THE SPECULATIVE VERIFICATION (the owner, 2026-12-12, approved; it reopens AGENTCTL.md's rejected "speculative
# stacking"). A checked change whose push waits for batch #N (checking), which it is not in, would owe a verify round
# on main once the batch lands: 36 such holds in 2026-12-09..12, 14.5 h, the round only starting after the batch. While
# the batch checks, the change is verified on the batch's TIP instead -- one round, in a free check tree -- and when the
# batch lands as it was checked, main IS that tip (batchpush.py pushes its tip as checked, or assembles it again), so
# the change pushes at once. The old rejection stacked every held change on the previous round's tip, a chain whose
# base mostly never landed (2516 rounds for 722); this one stands only on a batch's own tip, the one tree the queue
# already pushes whole (27 of the 36 holds), at most SPECULATIONS_IN_FLIGHT at a time, one per change and tip.
# CORRECTNESS: the verdict counts only when main is EXACTLY the sha it was verified on and the change's own commits are
# the ones verified (`head_of`); anything else -- the batch shrank, failed, bisected, was assembled again, main moved
# otherwise -- and it is dropped, the change going today's way (rebased onto main, its verdict kept or a round).
SPECULATION_KEY = "speculation"  # the change item's data key (merged on its own: the queue's record is another key)
SPECULATIONS_IN_FLIGHT = 1  # speculative rounds running at once: the runners are shared (20 in all), a failing batch
# throws its speculations away, and one round per batch tip covers the common case (one change held behind it)
SpeculationState = Literal["running", "passed", "failed", "void"]
Standing = Literal["adopt", "wait", "none"]


def speculation_of(item: dict[str, Any] | None) -> dict[str, Any] | None:
    """The change item's speculative verification record, if any."""
    return ((item or {}).get("data") or {}).get(SPECULATION_KEY)


def batch_tip(batch: dict[str, Any] | None) -> str | None:
    """The tip a CHECKING batch checks (the one tree it pushes whole), else None: assembling has none yet, a bisect or
    push is past the point where a speculation could still run before it lands."""
    data = (batch or {}).get("data") or {}
    return data.get("tip") if batch and batch.get("state") == "checking" and data.get("depth") != "red" else None


def speculation_wanted(e: dict[str, Any], spec: dict[str, Any] | None, batch: dict[str, Any] | None, running: int,
                       fix: bool) -> bool:
    """Whether checked change e, its push held behind `batch`, is verified speculatively on the batch's tip now: not a
    red fix (it never waits for a batch), not one of the batch's members, no speculation of it on that tip yet (ONE per
    change and tip, whatever it gave) and fewer than SPECULATIONS_IN_FLIGHT running."""
    tip = batch_tip(batch)
    return bool(tip) and not fix and _held_outside(e, batch) and running < SPECULATIONS_IN_FLIGHT \
        and (spec or {}).get("base") != tip and (spec or {}).get("state") != "running"


def _held_outside(e: dict[str, Any], batch: dict[str, Any] | None) -> bool:
    """Whether e is a checked change and none of the batch's members (whose push the batch itself is)."""
    return e.get("status") == "checked" and e["id"] not in (((batch or {}).get("data") or {}).get("members") or [])


def speculation_started(e: dict[str, Any], batch: dict[str, Any], t: float) -> dict[str, Any]:
    """The record of a speculation started now on the batch's tip (its state `running` until the round ends)."""
    return {"state": "running", "base": batch_tip(batch), "batch": batch["id"], "head_of": e.get("head"),
            "from_base": e.get("checked_base"), "started": t}


def speculation_standing(e: dict[str, Any], spec: dict[str, Any] | None, main: str, alive: bool) -> Standing:
    """What e's speculation stands for on main as it is now: `adopt` (passed on exactly this main, for exactly e's own
    commits: e pushes as verified), `wait` (its round still runs -- its checker alive -- on exactly this main: the round
    e would owe anyway) or `none` (no speculation, or one this main makes moot: dropped, today's way)."""
    if not spec or spec.get("base") != main or spec.get("head_of") != e.get("head"):
        return "none"
    if spec.get("state") == "passed" and spec.get("tip"):
        return "adopt"
    return "wait" if spec.get("state") == "running" and alive else "none"


def speculation_adopted(e: dict[str, Any], spec: dict[str, Any], verify_mode: str) -> dict[str, Any]:
    """The fields a passed speculation gives e: verified on its base (main now) at its tip, as a verify round on that
    main would have marked it (checkmark.mark_checked), its full check's base and tip kept."""
    return {"tip": spec["tip"], "checked_base": spec["base"], "checked_mode": verify_mode, "tree": spec.get("tree"),
            "full_base": e.get("full_base") or e.get("checked_base"), "full_tip": e.get("full_tip") or e.get("tip"),
            "verified_areas": spec.get("areas"),
            "checked_where": f"{e.get('checked_where') or ''}; verified speculatively on batch {spec.get('batch')}'s "
                             f"tip {spec['base'][:10]}, which landed as checked"}


def speculations_running(items: list[dict[str, Any]]) -> int:
    """How many of the change items carry a speculation still running."""
    return sum(1 for it in items if (speculation_of(it) or {}).get("state") == "running")
