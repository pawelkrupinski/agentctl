# agentctl, part `landdryrun`: land's dry run: the pre-push hook run against main, a failure judged against the known-red baseline, a network-shaped one requeued
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.queueknobs import knob_baseline
from agentctl.core import git, remote
from agentctl.context import Context
from agentctl.land import REDGATE
from agentctl.landnotlanded import refused
from agentctl.landbaseline import NETWORK_SHAPED, judge_against_baseline
from agentctl.landnetwork import network_requeue
from agentctl.landchecksrun import check_hook


def dry_run(repo: Any, hook: Any, head: Any, log_path: Any, attempt: Any, clock: Any, store: Any, mode: Any = "--range",
            rechecked: Any = False, cls: Any = "check", a: Any = None, judged: Any = None, *, ctx: Context) -> Any:
    """The repo hook's dry run over origin/main..head, admitted by the governor as a check (`red` for a fix of a red
    run), watched for a stall: None when it passed, else land's rc (0: handed to the queue as infra: clock, store)."""
    return DryRun(repo, hook, head, log_path, attempt, clock, store, mode, rechecked, cls, a, judged, ctx=ctx).run()


class DryRun:
    """One dry run of the hook (see dry_run): the checks, a failure judged against the known-red baseline, a pass
    clearing main's known red."""

    def __init__(self, repo: Any, hook: Any, head: Any, log_path: Any, attempt: Any, clock: Any, store: Any, mode: Any,
                 rechecked: Any, cls: Any, a: Any, judged: Any, *, ctx: Context) -> None:
        self.ctx = ctx
        self.repo, self.hook, self.head, self.log_path, self.attempt = repo, hook, head, log_path, attempt
        self.clock, self.store, self.mode, self.rechecked, self.cls, self.a, self.judged = clock, store, mode, rechecked, cls, a, judged

    def run(self) -> Any:
        rc, failed = check_hook(self.repo, self.hook, self.head, self.mode, self.cls, self.log_path, self.attempt,
                                machine=self.ctx.machine)
        return rc if failed is None else self._failed(failed)

    def _failed(self, out: Any) -> Any:
        """Land's rc for a failed run: judged against plain main's baseline unless the red gate refused it."""
        repo = self.repo
        if not REDGATE.search(out) and knob_baseline() != "0":
            main_at = git(repo, "rev-parse", f"{remote()}/main", check=False).stdout.strip()
            new, known = judge_against_baseline(repo, self.hook, self.head, out, self.log_path, machine=self.ctx.machine)
            if known is NETWORK_SHAPED:
                return network_requeue(repo, self.head, out, self.log_path, self.clock, self.store, self.a, ctx=self.ctx)
            if known and not new:
                return self._known_red(out, known, main_at)
            if known:
                print(f"KNOWN RED (not held against this change): {', '.join(sorted(known))}; NEW with this change: "
                      f"{', '.join(sorted(new))}", flush=True)
        return refused(self.store, repo, out, self.log_path, "the pre-push checks failed", ctx=self.ctx)

    def _known_red(self, out: Any, known: Any, main_at: Any) -> Any:
        """Every failure is main's own: the hook again with main's baseline written (it passes known reds, stored), or
        refused when that did not help."""
        checks = ", ".join(sorted(known))
        print(f"KNOWN RED: {checks} fail{'s' if len(known) == 1 else ''} the same way on plain {remote()}/main "
              f"(see `agentctl ci-why`, `Local checks`): not held against this change", flush=True)
        # MAIN MOVED UNDER THE BASELINE (issue 20261107T133552-2c7673: 35 min on 875d0d6bd7 while main moved on; the hook
        # looked up the new main's baseline, which nobody had run): judged again on the main it reads, a bounded few times
        rechecked = self.rechecked
        moved = rechecked and self.judged and main_at != self.judged and int(rechecked) < BASELINE_RECHECKS
        if not rechecked or moved:
            return dry_run(self.repo, self.hook, self.head, self.log_path, f"{self.attempt}, against the known-red baseline",
                           self.clock, self.store, self.mode, rechecked=int(rechecked) + 1, cls=self.cls, a=self.a, judged=main_at, ctx=self.ctx)
        return refused(self.store, self.repo, out, self.log_path,
                       f"the pre-push checks failed only where plain {remote()}/main fails too ({checks}; a known red, "
                       "claimable as `local`), and the hook still held them against it (no baseline mode, or no baseline "
                       "for this main), so this change lands once they are fixed on main (or with the fix)", ctx=self.ctx)


BASELINE_RECHECKS = 3  # dry runs against a known-red baseline at most, main moving under each



