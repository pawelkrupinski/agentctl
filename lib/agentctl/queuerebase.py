# agentctl, part `queuerebase`: a checked change brought onto main as it is now under the landing lock: its commits rebased, its verdict kept, or a new round asked
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Optional, Protocol
from agentctl.core import remote
from agentctl.repos import precheck_hook
from agentctl.waitingdir import wlog
from agentctl.conflicts import conflict_cause, conflict_paths
from agentctl.queueslots import queue_verdict, set_change
from agentctl.queue import (
    VERIFY_MODE, module_overlap, range_paths, verify_areas_supported, verify_supported)
from agentctl.queuerecheck import own_diff_changed, read_overlap, recheck_logged, recheck_reason
from agentctl.waiting import already_landed
from agentctl.treerebase import generated_round, rebase_in_tree


class PlanReads(Protocol):
    """What a change's rebase asks of its hook-plan reads (batchplanfault.ChangePlanHold): the plan words, and the whole
    rebase guarded so an environment fault holds the change (outcome `busy`) instead of asking a new round."""

    def read(self, hook: Any, tree: str, flag: str, paths: Any) -> Optional[list[str]]: ...

    def guarded(self, step: Callable[[str], Optional[str]], moved: str) -> Optional[str]: ...


def _verify_gap(tree_hook: Optional[str]) -> Optional[str]:
    """Why a hook that cannot verify the combined tree forces a full round, else None."""
    return f"no file overlap, but the hook has no {VERIFY_MODE} for the combined tree" if _cannot_verify(tree_hook) else None


def _cannot_verify(tree_hook: Optional[str]) -> bool:
    """Whether there is a hook and it has no verify mode for the combined tree."""
    return bool(tree_hook) and not verify_supported(tree_hook)


def _plan_unread_why(verify_why: Optional[str], kept: Optional[list[str]]) -> Optional[str]:
    """verify_why, or that the hook's plan could not be read when nothing is owed and nothing was kept."""
    return "the hook's plan could not be read" if not verify_why and kept is None else verify_why


class ChangeRebase:
    """One checked change's way onto main as it is now (under the landing lock): what it is pushed as (base, head, where it
    was checked, the checks its hook may skip), after `onto` rebased it, kept its verdict or asked for a new round."""

    def __init__(self, repo: str, d: str, e: dict[str, Any], tree: str, clock: Any, st: Any, *, plan: PlanReads) -> None:
        self.repo, self.d, self.e, self.tree, self.clock, self.st, self.plan = repo, d, e, tree, clock, st, plan
        self.hook = precheck_hook(repo)
        self.base, self.head, self.where = e["checked_base"], e["tip"], e.get("checked_where") or ""
        self.skip: Any = None
        self.full_base = e.get("full_base") or self.base

    def onto(self, moved: str) -> Optional[str]:
        """The change brought onto main at `moved`: None to push it, else the outcome (landed, queued, rejected; busy while
        the hook's plan cannot be read for the environment: held and noticed, never a full re-check of a passed change)."""
        return self.plan.guarded(self._onto, moved)

    def _onto(self, moved: str) -> Optional[str]:
        return self._rebased(moved) if moved != self.base else self._verified_if_asked()

    def _verified_if_asked(self) -> Optional[str]:
        """The combined tree's verification when the change was checked in verify mode, else None (push it)."""
        return self._combined_tree_verified() if self.e.get("checked_mode") == VERIFY_MODE else None

    def _rebased(self, moved: str) -> Optional[str]:
        conflicts: list[str] = []  # no regen command under the landing lock: a generated file's conflict is a new round's
        new_head, via = rebase_in_tree(self.st, self.d, self.tree, self.e, moved, regen=False, conflicts=conflicts)
        if via:
            already_landed(self.st, self.d, self.e, via if via != "an equivalent commit" else None)
            return "landed"
        return self._after_rebase(moved, new_head, conflicts)

    def _after_rebase(self, moved: str, new_head: Optional[str], conflicts: list[str]) -> Optional[str]:
        """What the rebased change asks: a regenerating round, rejection (it no longer applies), or its recheck."""
        owed = generated_round(self.tree, conflicts, self.base, moved, new_head)
        if owed:
            return self._regenerating_round(owed)
        return self._applied_or_rejected(moved, new_head, conflicts)

    def _applied_or_rejected(self, moved: str, new_head: Optional[str], conflicts: list[str]) -> Optional[str]:
        """The recheck of the rebased change, or its rejection when the rebase left no head (it no longer applies)."""
        if not new_head:
            # policy: no-longer-applies
            queue_verdict(self.st, self.d, self.e, "rejected", f"NOT LANDED: the change no longer applies on "
                          f"{remote()}/main {moved[:10]} (main moved during its checks"
                          f"{conflict_cause(self.tree, self.base, moved, conflicts)}): rebase onto {remote()}/main and "
                          "land again (it keeps its place in the queue)",
                          conflict_files=conflict_paths(conflicts), decided_on=moved)
            return "rejected"
        return self._recheck(moved, new_head)

    def _regenerating_round(self, owed: tuple[str, list[str]]) -> str:
        e = self.e
        what = f"main moved {owed[0]} ({', '.join(owed[1][:3])}): a new round, which regenerates them"
        set_change(self.st, self.d, e, "queued", cause="main-moved", data={"rounds": e.get("rounds", 0) + 1},
                   event={"text": f"{e['id']}: {what}"}, rounds=e.get("rounds", 0) + 1, retry_after=0, verify=True)
        wlog(self.d, f"{e['id']}: {what}: queued for a new round", self.clock.time())
        return "queued"

    def _recheck(self, moved: str, new_head: str) -> Optional[str]:
        """What main's move asks of the rebased change: its verdict kept, a new round, or (no hook) nothing."""
        tree_hook = self._tree_hook()
        moved_by, why = self._recheck_reason(tree_hook, moved, new_head)
        kept, verify_why = self._minimal_if_open(tree_hook, why, moved, new_head)
        if kept is not None:
            self._verdict_kept(moved, new_head, moved_by, kept)
            return None
        return self._round_or_push(tree_hook, moved, new_head, moved_by, why, verify_why)

    def _tree_hook(self) -> Optional[str]:
        """The precheck hook of the change's tree, when its repo has one."""
        return precheck_hook(self.tree) if self.hook else None

    def _minimal_if_open(self, tree_hook: Optional[str], why: Optional[str], moved: str, new_head: str) -> tuple[Any, Optional[str]]:
        """MINIMAL RECHECKS when nothing forces a full round and there is a hook: (the plan kept, why a round); else (None, None)."""
        return self._minimal_recheck(tree_hook, moved, new_head) if why is None and tree_hook else (None, None)

    def _round_or_push(self, tree_hook: Optional[str], moved: str, new_head: str, moved_by: str, why: Optional[str],
                       verify_why: Optional[str]) -> Optional[str]:
        """A new round when something forces it or the hook can verify the combined tree; else pushed with no re-check."""
        if why is not None or tree_hook:  # a new round, not an attempt: the full checks, or the combined tree's
            return self._new_round(moved, new_head, moved_by, why, verify_why)
        note = f"{moved_by}, no file overlap: pushed without re-check"  # no hook: nothing to check it with
        wlog(self.d, f"{self.e['id']}: {note}", self.clock.time())
        self.where = f"{self.where}; {note}"
        self._moved_to(moved, new_head)
        return None

    def _recheck_reason(self, tree_hook: Any, moved: str, new_head: str) -> tuple[str, Optional[str]]:
        """(how far main moved, why the change needs its full checks again or None)."""
        n, why = recheck_reason(self.tree, self.full_base, moved, new_head, range_paths(self.tree, moved, new_head),
                                full_tip=self.e.get("full_tip"))
        return f"main moved by {n} commit{'' if n == 1 else 's'}", why or _verify_gap(tree_hook)

    def _minimal_recheck(self, tree_hook: Any, moved: str, new_head: str) -> tuple[Any, Optional[str]]:
        """MINIMAL RECHECKS: a round only when its checks read what main changed. (the hook's plan, kept; or why a
        round)."""
        verify_why = self._overlap_or_diff_change(moved, new_head)
        kept = None if verify_why else self.plan.read(tree_hook, self.tree, "--plan", range_paths(self.tree, moved, new_head))
        return kept, _plan_unread_why(verify_why, kept)

    def _overlap_or_diff_change(self, moved: str, new_head: str) -> Optional[str]:
        """Why the verify round is owed: the checks read what main changed, or the rebase changed the change's own diff; else None."""
        tree = self.tree
        return read_overlap(tree, range_paths(tree, self.base, moved), range_paths(tree, moved, new_head)) \
            or self._own_diff_why(moved, new_head)

    def _own_diff_why(self, moved: str, new_head: str) -> Optional[str]:
        """That the rebase changed the change's own diff, when it did."""
        changed = own_diff_changed(self.tree, self.base, self.head, moved, new_head)
        return "the rebase changed its own diff" if changed else None

    def _verdict_kept(self, moved: str, new_head: str, moved_by: str, kept: Any) -> None:
        note = f"{moved_by} since its checks on {self.base[:10]}, no check of it reading what changed: its verdict kept"
        wlog(self.d, f"{self.e['id']}: {note}", self.clock.time())
        self.e["rechecks"] = recheck_logged(self.e, "kept", note, moved, self.clock.time())
        self.where, self.skip = f"{self.where}; {note}", kept
        self._moved_to(moved, new_head)

    def _moved_to(self, moved: str, new_head: str) -> None:
        self.e.pop("remote_run", None)
        self.base, self.head, self.e["tip"] = moved, new_head, new_head

    def _new_round(self, moved: str, new_head: str, moved_by: str, why: Optional[str], verify_why: Optional[str]) -> str:
        e, verify = self.e, why is None
        what = self._combined_tree_words(moved, new_head, verify_why) if verify else f"{why}: checked again"
        log = recheck_logged(e, "verify" if verify else "full", f"{moved_by}: {verify_why or why}", moved, self.clock.time())
        set_change(self.st, self.d, e, "queued", cause="main-moved", data={"rounds": e.get("rounds", 0) + 1, "rechecks": log},
                   event={"text": f"{e['id']}: {moved_by} since its checks, {what}"},
                   rounds=e.get("rounds", 0) + 1, retry_after=0, verify=verify, rechecks=log)
        wlog(self.d, f"{e['id']}: {moved_by} during its checks, {what}: queued for a new round", self.clock.time())
        return "queued"

    def _combined_tree_words(self, moved: str, new_head: str, verify_why: Optional[str]) -> str:
        tree = self.tree
        areas = module_overlap(range_paths(tree, self.full_base, moved), range_paths(tree, moved, new_head)) \
            if verify_areas_supported(tree) else []
        return ("no file overlap: its combined tree verified (every test config compiled, the touched modules' unit "
                "tests" + (f", the area tests: sbt modules both sides touch, {', '.join(areas)}" if areas else "") + ")"
                + (f", as {verify_why}" if verify_why else ""))

    def _combined_tree_verified(self) -> Optional[str]:
        """The combined tree passed: the change's own checks stand (the hook skips them), unless its plan is unread."""
        e = self.e
        self.skip = self.plan.read(precheck_hook(self.tree), self.tree, "--plan", range_paths(self.tree, self.base, self.head))
        if self.skip is None:
            set_change(self.st, self.d, e, "queued", cause="main-moved",
                       event={"text": f"{e['id']}: the hook's plan could not be read: checked again"},
                       retry_after=0, verify=False)
            return "queued"
        areas = e.get("verified_areas")
        self.where = (f"{self.where}; main moved since its full check on {self.full_base[:10]}: no file overlap, the "
                      "combined tree verified"
                      + (f" with the area tests (sbt modules both sides touch: {', '.join(areas)})" if areas else ""))
        e.pop("remote_run", None)
        return None


