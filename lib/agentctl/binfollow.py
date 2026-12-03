# agentctl, part `binfollow`: THE LIVE CHECKOUT FOLLOWS GREEN (the owner, 2026-12-03, "auto-update on every checkin"): ~/bin fast-forwards by
# itself to the newest origin/main commit whose tests.yml run is green. Nothing moved it before (every update was a hand-run
# `git -C ~/bin merge --ff-only origin/main`; twice in one week ~/bin lagged behind green: a governor waiter wedge, a stale alarm).
# THE RULES: only a fast-forward (never a merge, rebase or reset); only a clean tree on main (`main`, or `master`, the branch the
# live checkout is on); a dirty tree, another branch, a diverged HEAD or a refused fast-forward is left alone and said ONCE in the
# inbox (memo: the store's meta, cleared when the checkout moves or is quiet again). Compute then commit: `decide` is the pure
# rule over what was read once (head, branch, dirty, the target); `follow_commit` reads, decides, moves; `follow_step` is the
# laptop's sync-loop step (the runs read at most once a minute); selfpush calls `follow_commit` with the commit its own suite proved.
# A running agentctl is safe: modules are loaded at start and a process re-execs only onto COMMITTED code that passes its smoke check
# (coderestart.restart_gate), so a fast-forward between two ticks is what every hand-run one was.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass
from typing import Any, Callable, Optional
from agentctl.gitrepo import GitRepo
from agentctl.ports import CheckoutRepo, InboxSink, Run

MAIN_BRANCHES = ("main", "master")  # the live checkout is on `master` (CLAUDE.md lands with `push origin master:main`)
READ_EVERY = 60.0  # s between two readings of tests.yml's runs
THROTTLE = "bin follow"  # the process's throttle key (Caches.ran_at)
HELD = "bin_follow_held"  # the store's meta: the hold the owner was told, "<kind>@<head>"


@dataclass(frozen=True)
class Advance:
    frm: str
    to: str

    @property
    def line(self) -> str:
        return f"bin follow: advanced ~/bin {self.frm[:9]} -> {self.to[:9]}"


@dataclass(frozen=True)
class Hold:
    """Why ~/bin was not moved to a green commit it is behind: `kind` and `head` identify the hold (told once)."""
    kind: str
    head: str
    line: str


Outcome = Advance | Hold | None


def green_sha(runs: list[Run]) -> Optional[str]:
    """The head of the newest decided-green run (runs newest first), None when there is none."""
    for r in runs:
        if r.get("status") == "completed" and r.get("conclusion") == "success" and r.get("headSha"):
            return str(r["headSha"])
    return None


def decide(repo: GitRepo, head: Optional[str], branch: Optional[str], dirty: bool, target: Optional[str]) -> Outcome:
    """What ~/bin does about the green commit `target`: nothing (none, or HEAD already contains it), a Hold (not main, diverged,
    dirty), or the Advance. Pure over what was read once."""
    if not head or not target or repo.is_ancestor(target, head):
        return None
    behind = f"behind green {target[:9]}"
    if branch not in MAIN_BRANCHES:
        return Hold("branch", head, f"~/bin is on {branch or 'a detached HEAD'}, not main, {behind}: not advanced (put it back on main)")
    if not repo.is_ancestor(head, target):
        return Hold("diverged", head, f"~/bin has diverged from green {target[:9]} (HEAD {head[:9]} is not its ancestor): not advanced "
                    "(never a merge or reset: push or drop its own commits)")
    if dirty:
        return Hold("dirty", head, f"~/bin has uncommitted changes in tracked files and is {behind}: not advanced "
                    "(commit them in a worktree; edits in ~/bin trip WB)")
    return Advance(head, target)


def follow_words(outcome: Outcome) -> str:
    """What selfpush says of the follow after its push."""
    if isinstance(outcome, Hold):
        return f"~/bin NOT advanced -- {outcome.line}"
    return outcome.line if outcome else "~/bin already contains the pushed commit"


def follow_commit(repo: CheckoutRepo, target: Optional[str]) -> Outcome:
    """Read ~/bin's HEAD, branch and tree once, decide for the green commit `target` and fast-forward when the rule says so."""
    outcome = decide(repo, repo.resolve("HEAD"), repo.current_branch(), repo.dirty(), target) if target else None
    if isinstance(outcome, Advance) and not repo.fast_forward(outcome.to):
        return Hold("refused", outcome.frm, f"git refused the fast-forward of ~/bin {outcome.frm[:9]} -> {outcome.to[:9]} (an untracked file in the way?)")
    return outcome


def green_target(repo: CheckoutRepo, runs: list[Run]) -> Optional[str]:
    """The newest green run's commit as this clone holds it: fetched once when it is not held yet, None when it still is not."""
    sha = green_sha(runs)
    if sha and repo.resolve(sha) is None:
        repo.fetch()
    return repo.resolve(sha) if sha else None


def said_once(outcome: Outcome, store: Any, inbox: InboxSink) -> list[str]:
    """A Hold goes to the inbox once (per kind and HEAD); an Advance is the line to log. The memo is cleared by anything else."""
    key = f"{outcome.kind}@{outcome.head}" if isinstance(outcome, Hold) else ""
    if key != (store.meta_get(HELD, "") or ""):
        store.meta_set(HELD, key)
        if isinstance(outcome, Hold):
            inbox.write("bin follow", outcome.line, [outcome.line], [], 1)
    return [outcome.line] if isinstance(outcome, Advance) else []


def follow_step(repo: CheckoutRepo, read_runs: Callable[[], list[Run]], store: Any, now: float, ran_at: dict[str, float], *,
                inbox: InboxSink) -> list[str]:
    """The sync loop's step: at most every READ_EVERY s, read tests.yml's runs once and follow the newest green commit; the lines to log.
    Runs that cannot be read move nothing."""
    if now - ran_at.get(THROTTLE, 0.0) < READ_EVERY:
        return []
    ran_at[THROTTLE] = now
    try:
        runs = read_runs()
    except (Exception, SystemExit):
        return []
    return said_once(follow_commit(repo, green_target(repo, runs)), store, inbox)
