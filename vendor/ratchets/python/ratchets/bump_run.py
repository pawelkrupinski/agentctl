"""ONE REPOSITORY'S BUMP, run: worktree, the pin moved, the parity judged, the repository's checks, one commit, and with `land`
its landing. Every command goes through the injected `Host` (a test hands one over a recording runner); every decision is bump_plan's.

A step's exit code is its verdict: 0 passed, 2 could not tell (the repository is `unread`, exit 2), anything else stops the
repository (`stopped`, exit 1) with the step's name and the tail of its output; a stopped repository's worktree is left for
inspection and named. The repository's whole bump is bounded by its `timeout`; each step by what is left of it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

from ratchets import bump_plan
from ratchets.bump_plan import COULD_NOT_TELL, Row, fill, tail
from ratchets.bump_ports import Host, Reply
from ratchets.bump_table import Consumer

STEP_LIMIT = 3600  # seconds one step may take, within the repository's own bound
SHORT = 60
PIN_LIMIT, WORKTREE_LIMIT, COMMIT_LIMIT = 300, 600, 300


@dataclass(frozen=True)
class Failure:
    report: str
    code: int


@dataclass(frozen=True)
class Run:
    """What one bump of one consumer is told: the release, the run's folder, its deadline and whether to land."""
    tag: str
    commits: Dict[str, str]
    folder: str
    library_url: str
    deadline: float
    land: bool


class Bump:
    def __init__(self, host: Host, consumer: Consumer, run: Run, now: Callable[[], float], say: Callable[[str], None]) -> None:
        self.host, self.consumer, self.run, self.now, self.say = host, consumer, run, now, say
        self.tree = consumer.repo
        self.pin = "?"

    def go(self) -> Row:
        pin = self.read_pin()
        if isinstance(pin, Row):
            return pin
        self.pin = pin
        if pin == self.run.tag:
            return Row(self.consumer.name, "skipped", f"{pin} (already at)", result="already at")
        return self.start() or self.move()

    def move(self) -> Row:
        """The steps on the made worktree: before, the pin, the parity, the staging with the checks, the commit."""
        for scripts, parity in ((self.consumer.before, "-"), (self.pin_steps(), "-"), (self.consumer.parity, "differs")):
            failed = self.steps(scripts)
            if failed:
                return self.stopped(failed, parity)
        failed = self.steps([f"git add {' '.join(self.consumer.paths)}", *self.consumer.check])
        return self.stopped(failed, "identical", "fails") if failed else self.commit_and_land()

    def script(self, text: str, cwd: str, seconds: float) -> Reply:
        filled = fill(text, self.run.tag, self.run.folder, self.tree)
        return self.host.script(filled, cwd, seconds, f"{self.run.folder}/tmp")

    def read_pin(self) -> "str | Row":
        reply = self.script(bump_plan.read_pin_command(self.consumer), self.consumer.repo, PIN_LIMIT)
        pin = bump_plan.current_pin(self.consumer, reply.out, self.run.commits) if reply.code == 0 else None
        return pin or Row(self.consumer.name, "unread", result=f"cannot read the pin (rc {reply.code}): {tail(reply.text, 3)}")

    def start(self) -> Optional[Row]:
        """The run folder and the worktree; None when both are made."""
        name = self.consumer.name
        made = self.host.make_folder(f"{self.run.folder}/tmp")
        if made.code != 0:
            return Row(name, "unread", self.pin, result=f"no run folder {self.run.folder}: {tail(made.text, 3)}")
        done = self.script(bump_plan.worktree_script(self.consumer, self.run.tag), self.consumer.repo, WORKTREE_LIMIT)
        lines = done.out.strip().splitlines()
        if done.code != 0 or not lines:
            return Row(name, "stopped", self.pin, result=f"worktree not made (rc {done.code}): {tail(done.text, 5)}")
        self.tree = lines[-1].strip()
        self.say(f"{name}: worktree {self.tree}")
        return None

    def pin_steps(self) -> List[str]:
        """The library clone when a command asks for it, then the move itself."""
        move = bump_plan.pin_script(self.consumer)
        return [f"git clone --quiet {self.run.library_url} {{library}}", move] if "{library}" in move else [move]

    def steps(self, scripts: Sequence[str]) -> Optional[Failure]:
        """Each script in the worktree under the repository's deadline; the first failure, None when all passed."""
        for text in scripts:
            failed = self.step(text)
            if failed:
                return failed
        return None

    def step(self, text: str) -> Optional[Failure]:
        left = self.run.deadline - self.now()
        label = fill(text, self.run.tag, self.run.folder, self.tree).splitlines()[0][:80]
        if left <= 0:
            return Failure(f"{label}: the repository's deadline passed", 124)
        self.say(f"{self.consumer.name}: {label}")
        done = self.script(text, self.tree, min(STEP_LIMIT, left))
        return None if done.code == 0 else Failure(f"{label}: rc {done.code}\n{tail(done.text)}", done.code)

    def stopped(self, failure: Failure, parity: str, checks: str = "-") -> Row:
        """`unread` when the failing step itself answered `could not tell` (2), else `stopped`; the worktree is left."""
        self.say(f"{self.consumer.name}: STOPPED at {failure.report}\n  worktree left at {self.tree}")
        status = "unread" if failure.code == COULD_NOT_TELL else "stopped"
        return Row(self.consumer.name, status, f"{self.pin} -> {self.run.tag}", parity, checks,
                   f"{failure.report.splitlines()[0]} (worktree {self.tree})")

    def commit_and_land(self) -> Row:
        c, tag = self.consumer, self.run.tag
        pins = f"{self.pin} -> {tag}"
        message = bump_plan.commit_message(c, tag, self.pin)
        done = self.host.git(["commit", "--quiet", "-F", "-", "--", *c.paths], self.tree, COMMIT_LIMIT, message)
        sha = self.host.git(["rev-parse", "--short", "HEAD"], self.tree, SHORT).out.strip()
        if done.code != 0:
            return Row(c.name, "stopped", pins, "identical", "ok", f"commit refused: {tail(done.text, 5)} (worktree {self.tree})")
        return self.landed(pins, sha) if self.run.land else Row(
            c.name, "done", pins, "identical", "ok", f"committed {sha}; land: {bump_plan.land_hint(c, self.tree)}")

    def landed(self, pins: str, sha: str) -> Row:
        failed = self.steps(self.consumer.land)
        if failed:
            return Row(self.consumer.name, "stopped", pins, "identical", "ok",
                       f"commit {sha}, landing stopped at {failed.report.splitlines()[0]} (worktree {self.tree})")
        return Row(self.consumer.name, "done", pins, "identical", "ok", f"landed {sha}")
