# agentctl, part `batchrounds`: the depth of an assembled batch's round: the full landing check a member owes, or the verify round, and the kept pre-check at green
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git
from agentctl.repos import precheck_hook
from agentctl.generated import without_generated
from agentctl.queue import VERIFY_MODE, forces_full_recheck, range_paths, verify_supported
from agentctl.queuerecheck import read_overlap, recheck_reason
from agentctl.ports import Item


# ONE ROUND, THE DEEPEST A MEMBER OWES (2026-11-23, batch #109: five of its seven changes were left out for a FULL
# round each -- main had changed what selects their checks -- and checked alone, one at a time, then verified one at a
# time behind each other: batch: 0 for hours). A push batch takes every change owing a round; when THE RULE sends one
# of them to a full round (against main plus the members before it), one is a queued change with no check of its own,
# or the assembly resolved a member's conflict, the batch's ONE round is the full landing check instead of the verify
# round -- nobody is left out, and every member lands in its one push.
def push_batch_full_round(tree: str, kept: list[dict[str, Any]], base: str) -> str | None:
    """Why the assembled push batch's one round must be the FULL landing check (member_full_round of each member
    against main plus the members before it), or None when the verify round suffices. Leaves the tree at its tip."""
    hook, prev, why = precheck_hook(tree), base, None
    for e in kept:
        why = member_full_round(tree, hook, e, prev, base)
        if why:
            break
        prev = e["tip"]
    git(tree, "checkout", "-q", "--force", "--detach", kept[-1]["tip"] if kept else base)
    return why


def member_full_round(tree: str, hook: str | None, e: dict[str, Any], prev: str, base: str) -> str | None:
    """Why push batch member e owes a FULL round on prev (main plus the members before it): never checked, its
    conflict resolved in the batch, or THE RULE (recheck_reason); None when its verify round suffices."""
    if e.get("status") == "queued" and not e.get("verify"):
        return f"{e['id']} has no check of its own"
    if e.get("autoresolved"):
        return f"{e['id']}'s conflict was resolved in the batch"
    git(tree, "checkout", "-q", "--force", "--detach", e["tip"])
    why = recheck_reason(tree, e.get("full_base") or e.get("checked_base") or base, prev, e["tip"],
                         range_paths(tree, prev, e["tip"]), full_tip=e.get("full_tip"))[1]
    if why is None and not verify_supported(hook):
        why = f"the hook has no {VERIFY_MODE} for the combined tree"
    return why and f"{e['id']}: {why}"


def batch_round_depth(tree: str, kept: list[dict[str, Any]], base: str, depth: str) -> tuple[str, str]:
    """(the batch's depth, what its full round is) once assembled: a push batch (`verify`) whose member owes a full
    round becomes `full` (ONE ROUND, THE DEEPEST A MEMBER OWES); a backlog batch's full round is its own."""
    return _round_depth(depth, push_batch_full_round(tree, kept, base) if depth == "verify" else None)


def _round_depth(depth: str, why: str | None) -> tuple[str, str]:
    """`full` when a push batch's member owes a full round (`why`), else the batch's own depth."""
    if why:
        return "full", f"a push batch, the full landing check: {why}"
    return depth, "a backlog: the full landing check"


def union_base(tree: str, members: list[dict[str, Any]], base: str) -> str:
    """The push batch's verify range base: the oldest of its members' full-check bases (base when none is read)."""
    bases = sorted({e.get("full_base") or e.get("checked_base") or base for e in members})
    if len(bases) == 1:
        return bases[0]
    r = git(tree, "merge-base", "--octopus", *bases, check=False)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else base


def _is_precheck_of(pre: dict[str, Any], kept: list[dict[str, Any]]) -> bool:
    """The recorded red pre-check (with its base) was of exactly these members."""
    return bool(pre) and pre.get("members") == [e["id"] for e in kept] and bool(pre.get("base"))


def green_batch_depth(tree: str, it: Item, kept: list[dict[str, Any]], base: str, tip: str) -> tuple[str, str]:
    """(depth, why) of the waiting batch at green (THE BATCH IS THE MECHANISM): `kept` when its members are exactly its
    red pre-check's and no check of theirs reads what main changed since, else `fast` (the combined tree's fast check,
    as before)."""
    pre = it["data"].get("prechecked") or {}
    if not _is_precheck_of(pre, kept):
        return "fast", "not its red pre-check's members"
    if pre["base"] == base:
        return "kept", f"pre-checked as one on {base[:10]}, main unchanged since"
    landed, mine = range_paths(tree, pre["base"], base), range_paths(tree, base, tip)
    if any(forces_full_recheck(p) for p in landed) or without_generated(tree, sorted(set(landed) & set(mine))):
        return "fast", "main changed what it changes"
    why = read_overlap(tree, landed, mine)
    if why:
        return "fast", why
    n = len(git(tree, "rev-list", f"{pre['base']}..{base}", check=False).stdout.split())
    return "kept", (f"pre-checked as one on {pre['base'][:10]}; main moved by {n} commit{'' if n == 1 else 's'} since, "
                    "no check of it reading what changed: its verdict kept")
