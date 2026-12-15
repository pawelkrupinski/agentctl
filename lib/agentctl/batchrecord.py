# agentctl, part `batchrecord`: what every batch attempt did, kept on its item (members, check, bisect rounds, result), and its `analyze --type batch` rows
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# The batch item's `attempts` (2026-12-15, the owner: "landing time by batch size can't be measured properly"): one entry
# per time the batch was assembled and sent to be checked -- its members and size, start, check verdict, each bisect
# round (prefix size, verdict, start, end), the culprit and its judgement, and the result (`pushed` with the sha, `failed`,
# `reassembled`, ...). A change's entry gets `batch_ids` (every batch it was in) and, rejected, `rejected_by`.
# Record and report only: nothing here decides what a batch does.

from typing import Any, Callable
from agentctl.statemachines import StaleVersion

Attempts = list[dict[str, Any]]
RECORD_TRIES = 3


def attempt_began(attempts: Attempts, members: list[str], depth: str, tip: str, base: str, now: float, check: str | None = None) -> Attempts:
    """`attempts` with a new one: the batch assembled `members` (ids, in batch order) and sent them to be checked."""
    return [*attempts, {"n": len(attempts) + 1, "members": members, "size": len(members), "depth": depth, "tip": tip,
                        "base": base, "started": now, "check": check, "rounds": []}]


def with_newest_attempt(attempts: Attempts, **fields: Any) -> Attempts:
    """`attempts` with the newest one's fields set (none yet: unchanged)."""
    return [*attempts[:-1], {**attempts[-1], **fields}] if attempts else attempts


def attempt_checked(attempts: Attempts, verdict: str, start: float, end: float) -> Attempts:
    return with_newest_attempt(attempts, check=verdict, check_started=start, check_ended=end)


def attempt_round(attempts: Attempts, size: int, ok: bool, stalled: bool, start: float, end: float) -> Attempts:
    """The newest attempt's bisect round: the first `size` members' prefix checked, its verdict, start and end."""
    verdict = "stalled" if stalled else "pass" if ok else "fail"
    rounds = [*(attempts[-1].get("rounds") or []), {"members": size, "verdict": verdict, "start": start, "end": end}] if attempts else []
    return with_newest_attempt(attempts, rounds=rounds)


def with_culprit(attempts: Attempts, culprit: str, judgement: str | None = None) -> Attempts:
    """The newest attempt's culprit, and (once judged) `rejected` or `alone`."""
    return with_newest_attempt(attempts, culprits=[culprit], **({"culprit_verdict": judgement} if judgement else {}))


def attempt_ended(attempts: Attempts, result: str, now: float, **fields: Any) -> Attempts:
    return with_newest_attempt(attempts, result=result, ended=now, **fields)


def batch_ids_with(entry: dict[str, Any], batch_id: str) -> list[str]:
    """A change's `batch_ids` with this batch added once."""
    ids = list(entry.get("batch_ids") or [])
    return ids if batch_id in ids else [*ids, batch_id]


def record_attempts(st: Any, bid: str, update: Callable[[Attempts], Attempts]) -> bool:
    """Batch `bid`'s attempts replaced by update(attempts), read again on a stale version; False when it never took
    (a batch gone, or moved under every try): recording never holds a batch."""
    for _ in range(RECORD_TRIES):
        it = st.item("batch", bid)
        if not it:
            return False
        try:
            st.update_item("batch", bid, it["version"], {"attempts": update(list((it.get("data") or {}).get("attempts") or []))})
            return True
        except StaleVersion:
            continue
    return False


def attempt_row(batch_id: str, a: dict[str, Any], now: float) -> dict[str, Any]:
    """One attempt as a report row (seconds: its length, or its age while it runs)."""
    end = a.get("ended")
    return {"batch": batch_id, "attempt": a["n"], "size": a["size"], "members": a["members"], "depth": a.get("depth"),
            "started": a["started"], "check": a.get("check"), "rounds": a.get("rounds") or [],
            "culprits": a.get("culprits") or [], "culprit_verdict": a.get("culprit_verdict"),
            "result": a.get("result"), "pushed_sha": a.get("pushed_sha"), "ended": end,
            "seconds": (now if end is None else end) - a["started"]}


def in_window(a: dict[str, Any], since: float) -> bool:
    """An attempt that started in the window or still runs."""
    return float(a["started"]) >= since or a.get("ended") is None


def attempt_rows(items: list[dict[str, Any]], since: float, now: float) -> list[dict[str, Any]]:
    """One row per recorded attempt of the batch items that started in the window or still run, oldest first."""
    rows = [attempt_row(it["id"], a, now) for it in items for a in (it.get("data") or {}).get("attempts") or [] if in_window(a, since)]
    return sorted(rows, key=lambda r: r["started"])


def attempt_lines(rows: list[dict[str, Any]]) -> list[str]:
    """The attempts as text: failed ones (a failed check, bisected) with their rounds and culprit."""
    failed = [r for r in rows if r["check"] == "failed"]
    out = [f"batch attempts: {len(rows)} ({len(failed)} failed its check, then bisected)"]
    for r in rows:
        line = (f"  {r['batch']}.{r['attempt']} size {r['size']} {r['depth']}: check {r['check'] or '-'}, {len(r['rounds'])} bisect round(s)"
                + (f", culprit {', '.join(r['culprits'])} {r['culprit_verdict'] or ''}".rstrip() if r["culprits"] else "")
                + f", {r['result'] or 'running'}" + (f" {r['pushed_sha'][:10]}" if r["pushed_sha"] else "") + f", {r['seconds'] / 60:.0f} min")
        out.append(line)
        out.extend(f"      round {i + 1}: first {x['members']} member(s) {x['verdict']}, {(x['end'] - x['start']) / 60:.0f} min"
                   for i, x in enumerate(r["rounds"]))
    return out
