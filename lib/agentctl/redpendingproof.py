# agentctl, part `redpendingproof`: a landed fix and the run that proves it: cleared by it, refuted by it, or cleared before it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.workflows import LOCAL_FLOW
from agentctl.onmain import contains_local
from agentctl.redrecord import RED_RECURRING, lease_is_live, red_lease
from agentctl.red import fix_failed_said, red_close, red_keep_holder, red_move, red_stop_holder
from agentctl.redfixes import red_refuted_with
from agentctl.landwatchlook import WATCH_SLACK
from agentctl.redoffer import red_offer
from agentctl.redpendingcase import PendingCase
from agentctl.blameverdict import blame_refuted


class FixProof:
    """A landed fix and the run that proves it. Each stage answers what the tick did (a list of lines),
    or None for the next stage."""

    def __init__(self, case: PendingCase) -> None:
        self.case = case

    # -- a landed fix: the run that proves it
    def read_run(self) -> None:
        """The fix's sha, the latest decided run of the workflow, and whether that run holds the fix (contains it)."""
        case = self.case
        f = case.f
        case.sha = f.get("sha") or ""
        case.last = case.latest_run()
        sha, last = case.sha, case.last
        inside = contains_local(case.repo, sha, last.get("headSha")) if sha and last else False
        case.holds = bool(inside) or (inside is None and case.run_after_fix(last, WATCH_SLACK))
        if case.d.get("workflow") == LOCAL_FLOW:
            case.holds = case.gone

    def run_cleared(self) -> list[str] | None:
        case = self.case
        d, last, sha = case.d, case.last, case.sha
        if not (case.cleared() and (case.holds or d.get("red_kind") in ("local", "flake", "stuck-run", "predicts"))):
            return None
        if d.get("red_kind") == "flake" and not case.holds:
            return []
        line = f"FIX OK: {case.what} cleared by {sha[:10]}" + (f" (#{last.get('number')})" if last else "")
        return case.fix_ok(line, stop=(f"verified by {sha[:10]}", "red verified"))

    def run_refuted(self) -> list[str] | None:
        """THE FIX DID NOT FIX IT: refuted, its holder's lease dropped, offered again with the failed fix in the picture --
        an UNPROVEN fix's holder keeps the red (A FIX WITH NO REPLAY KEEPS ITS FIXER): back to it, leased."""
        case = self.case
        d, last = case.d, case.last
        if not (case.obs is not None and case.holds and d["key"] in case.obs
                and str(case.obs[d["key"]]["run"].get("databaseId")) == str(last.get("databaseId"))):
            return None
        row = case.store.get(red_lease(d["key"]))
        if case.f.get("unproven") and lease_is_live(row, case.t):
            return self.refuted_unproven(row)
        return self.refuted_fix()

    def refuted_unproven(self, row: dict[str, Any]) -> list[str]:
        case = self.case
        d, f, sha, last = case.d, case.f, case.sha, case.last
        line = fix_failed_said(d, sha, last, inbox=case.inbox)
        red_keep_holder(row, f"{line}: the red is still yours -- fix it again, with a `Fix-Replay:` this time")
        h = case.entry(f.get("entry") or sha[:10], f"fix {sha[:10]} refuted by #{last.get('number')} (unproven; its holder keeps it)")
        red_move(case.store, case.it, "leased", f"{line}: back to {row['holder']}",
                 data={"attempts": case.attempts(), "fix": None, "holder": row["holder"],
                       "refuted": red_refuted_with(d, sha),
                       "history": case.history_with(h)})
        return [line]

    def refuted_fix(self) -> list[str]:
        case = self.case
        d, f, sha, last = case.d, case.f, case.sha, case.last
        red_stop_holder(case.store, d["key"], f"your fix {sha[:10]} is refuted by #{last.get('number')}", "fix refuted",
                        force=True)
        refuted_blame = blame_refuted(case.repo, d.get("blame"), sha)  # the red's own revert: the culprit was wrong
        line = fix_failed_said(d, sha, last, inbox=case.inbox)
        refuted = red_refuted_with(d, sha)
        h = case.entry(f.get("entry") or sha[:10], f"fix {sha[:10]} refuted by #{last.get('number')}",
                       session=f.get("session"), worktree=f.get("worktree"))
        red_offer(case.store, case.it, line, data={"attempts": case.attempts(), "refuted": refuted, "fix": None,
                                                   "history": case.history_with(h),
                                                   "recurring": len(refuted) >= RED_RECURRING,
                                                   **({"blame": refuted_blame} if refuted_blame else {})})
        if not refuted_blame:
            return [line]
        line2 = (f"RED REVERT REFUTED: {case.what}: reverting {sha[:10]} did not clear it, so its change was not "
                 "the culprit: it is relanded (its revert reverted) and the red goes to the normal fixer")
        case.inbox.write("red", line2, [line2], [], 1)
        return [f"{line}\n{line2}"]

    def run_before_fix(self) -> list[str] | None:
        case = self.case
        if not (case.cleared() and not case.holds):
            return None
        red_close(case.store, case.it, "cleared", f"a run before its fix {case.sha[:10]} no longer fails this way", inbox=case.inbox)
        return [f"cleared {case.what}"]
