# agentctl, part `batchstarted`: what an assembled batch comes to: its one member left alone, kept on its red pre-check, or its checking started and watched
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.timefmt import iso_at
from agentctl.waitingdir import ChangeRecords
from agentctl.batchitem import batch_move, batch_row
from agentctl.leases import lease_live
from agentctl.queueslots import set_change
from agentctl.queuerecheck import recheck_logged
from agentctl.batchmembers import batch_kind
from agentctl.batchexecutor import spawn_batch_executor
from agentctl.batchplan import BatchTick
from agentctl.batchrecord import attempt_began, batch_ids_with


def batch_left_alone(tick: BatchTick, asm: Any) -> list[str]:
    """Only one member is left: it is checked (a push batch's: pushed) alone, as any change, its own tip kept."""
    for e in asm.kept:
        if e.get("status") == "checked" and asm.tips.get(e["id"]):
            e["tip"] = asm.tips[e["id"]]
            ChangeRecords(tick.st, tick.d).save(e)
    it = tick.it
    batch_move(tick.st, it, "landed", {"members": []}, text=f"batch {it['id']}: no {batch_kind(it)} left to form")
    return [f"batch {it['id']}: no {batch_kind(it)} left to form"]


def batch_kept_on_precheck(tick: BatchTick, asm: Any, why: str) -> list[str]:
    """The waiting batch's red pre-check stands at green: assembled, checking and pushing in one pass, no check again."""
    it, st, kept = tick.it, tick.st, asm.kept
    ids = [e["id"] for e in kept]
    moved = (it["data"].get("prechecked") or {}).get("base") != asm.base
    for e in kept if moved else ():  # MINIMAL RECHECKS' log, as a lone change's (land status, kept_verdicts)
        e["rechecks"] = recheck_logged(e, "kept", why, asm.base, tick.t)
        ChangeRecords(tick.st, tick.d).save(e)
    batch_move(st, it, "checking", {"members": ids, "tip": asm.tip, "base": asm.base, "tree": asm.i, "cls": "check", "depth": "fast",
                                    "attempts": attempt_began(it["data"].get("attempts") or [], ids, "fast", asm.tip, asm.base, tick.t, "kept")},
               text=f"batch {it['id']}: {why}")
    for e in kept:
        e["batch_ids"] = batch_ids_with(e, it["id"])
        ChangeRecords(st, tick.d).save(e)
    batch_move(st, batch_row(st, it["id"]), "pushing", {"kept": why},
               text=f"batch {it['id']}: {asm.tip[:10]} pushed on its red pre-check, no check again")
    return [f"batch {it['id']}: assembled {len(kept)} change(s), {why}"]


def batch_checking_started(tick: BatchTick, asm: Any) -> list[str]:
    """The assembled batch goes to be checked: its members are the batch's until it lands them or lets them go, and its
    executor starts."""
    it, st, d, kept, tip, base, depth = tick.it, tick.st, tick.d, asm.kept, asm.tip, asm.base, asm.depth
    ids = [e["id"] for e in kept]
    batch_move(st, it, "checking", {"members": ids, "tip": tip, "base": base, "tree": asm.i,
                                    "cls": "red" if tick.fix_waits else "check", "depth": depth,
                                    "attempts": attempt_began(it["data"].get("attempts") or [], ids, depth, tip, base, tick.t),
                                    **({"range_base": asm.range_base} if asm.range_base else {})},
               text=f"batch {it['id']}: checking {len(kept)} change(s) at {tip[:10]} on {base[:10]}"
                    + {"full": f" ({asm.full_round})",
                       "verify": f" (a push batch: one verify round over {(asm.range_base or base)[:10]}..{tip[:10]})"}
                    .get(depth, ""))
    for e in kept:
        if asm.full:
            member_checking(st, d, it, e, len(kept), tip, depth)
        else:
            e["batch_ids"] = batch_ids_with(e, it["id"])
            ChangeRecords(st, d).save(e)
    spawn_batch_executor(tick.repo, d, it["id"])
    return [f"batch {it['id']}: assembled {len(kept)} change(s), checking {tip[:10]}"]


def member_checking(st: Any, d: str, it: Any, e: Any, n: Any, tip: str, depth: Any) -> None:
    """Entry e is checking in batch `it` (`n` members at `tip`); a conflict the assembly resolved is told to its author."""
    now = iso_at(st.clock())
    verify: dict[str, Any] = {"verify": True, "rounds": e.get("rounds", 0) + (e.get("status") == "checked")} if depth == "verify" else {}
    resolved = "; ".join(f"{m['file']} ({', '.join(m['hunks'])})" for m in e.get("autoresolved") or [])
    set_change(st, d, e, "checking", cause="batch", data={"autoresolved": resolved or None},
               event={"text": f"{e['id']}: checking in {batch_kind(it)} {it['id']} "
                              f"({n} change(s) at {tip[:10]})"
                              + (f"; its conflict AUTO-RESOLVED in the batch, the batch's full check its "
                                 f"verification: {resolved}" if resolved else ""),
                      **({"audience": {"worktree": e.get("worktree")}} if resolved else {})},
               backlog_batch=it["id"], batch_ids=batch_ids_with(e, it["id"]), since=now, round_since=now, **verify)


def batch_executor_alive(tick: BatchTick, fail: Callable[[dict[str, Any], str], dict[str, Any]]) -> list[str]:
    """A checking or bisecting batch: left to its executor while it holds its lease; started again when it does not (or,
    past the batch's deadline, `fail`ed: batchitem.batch_fail with the batch and why)."""
    it = tick.it
    if lease_live(f"check/batch-{it['id']}", tick.st):
        return []
    if tick.t > it["deadline"]:
        return [fail(it, "its check passed its deadline with no live checker")["state"]]
    spawn_batch_executor(tick.repo, tick.d, it["id"])
    return [f"batch {it['id']}: its executor started again"]
