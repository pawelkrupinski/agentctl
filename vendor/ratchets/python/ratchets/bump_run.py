"""ONE REPOSITORY'S BUMP, run: worktree, the pin moved, the parity judged, the repository's checks, one commit, and with `land`
its landing. Every command goes through the injected `Host` (a test hands one over a recording runner); every decision is bump_plan's.

A step's exit code is its verdict: 0 passed, 2 could not tell (the repository is `unread`, exit 2), anything else stops the
repository (`stopped`, exit 1) with the step's name and the tail of its output; a stopped repository's worktree is left for
inspection and named. The repository's whole bump is bounded by its `timeout`; each step by what is left of it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ratchets import bump_lock, bump_paths, bump_plan
from ratchets.bump_paths import Judgement, Rule
from ratchets.bump_plan import COULD_NOT_TELL, Row, StepOutcome, fill_row, parity_summary, tail
from ratchets.bump_ports import Host, Reply
from ratchets.bump_table import Consumer

# sun_path on macOS holds 104 bytes. sbt 2.1.3 binds its forked-test worker socket at
# `<java.io.tmpdir>/.sbt-fork-ipc/fork-<random long>.sock` (WorkerExchange.newIpcSocketPath, used when XDG_RUNTIME_DIR is unset); a longer
# path fails every forked testOnly with `java.net.SocketException: Unix domain path too long`.
SOCKET_PATH_LIMIT = 104
FORK_SOCKET_TAIL = "/.sbt-fork-ipc/fork-" + "0" * 20 + ".sock"  # a random long is at most 20 digits
SCRATCH_ROOT = "/tmp/rb"  # short on purpose: a run's java.io.tmpdir is <SCRATCH_ROOT>/<epoch>-<consumer index>


def fork_socket_length(scratch: str) -> int:
    """Bytes of the longest forked-test socket path sbt binds under this java.io.tmpdir."""
    return len((scratch + FORK_SOCKET_TAIL).encode())


TIMED_OUT = 124  # tool_process's exit for a command ended by its bound
SHORT = 60
PIN_LIMIT, WORKTREE_LIMIT, COMMIT_LIMIT = 300, 600, 300


@dataclass(frozen=True)
class Failure:
    report: str
    code: int
    output: str = ""  # the step's whole output (the report keeps its tail)


@dataclass(frozen=True)
class Run:
    """What one bump of one consumer is told: the release, the run's folder, its deadline and whether to land."""
    tag: str
    commits: Dict[str, str]
    folder: str
    scratch: str  # the run's java.io.tmpdir and TMPDIR; short, see SOCKET_PATH_LIMIT
    library_url: str
    deadline: float
    land: bool
    locks: str = ""
    owner: str = ""
    classes: Tuple[Rule, ...] = ()  # consumers/bump-classes.tsv; none = every bump runs its full parity


class Bump:
    def __init__(self, host: Host, consumer: Consumer, run: Run, now: Callable[[], float], say: Callable[[str], None]) -> None:
        self.host, self.consumer, self.run, self.now, self.say = host, consumer, run, now, say
        self.tree = consumer.repo
        self.pin = "?"
        self.parity_note = ""

    def go(self) -> Row:
        pin = self.read_pin()
        if isinstance(pin, Row):
            return pin
        self.pin = pin
        if pin == self.run.tag:
            return Row(self.consumer.name, "skipped", f"{pin} (already at)", result="already at")
        refused = bump_lock.take(self.host, self.run.locks, self.consumer.name, self.run.tag, self.run.owner, int(self.now()), self.say)
        if refused:
            return Row(self.consumer.name, "stopped", pin, result=refused)
        try:
            return self.start() or self.move()
        finally:
            bump_lock.release(self.host, self.run.locks, self.consumer.name)

    def move(self) -> Row:
        """The steps on the made worktree: before, the pin, the parity (unless the library diff touches only code no gate runs), the
        staging with the checks, the commit."""
        judged = self.judge_diff()
        if judged and judged.unclassified:
            return Row(self.consumer.name, "unread", f"{self.pin} -> {self.run.tag}", result=f"{judged.why} (worktree {self.tree})")
        skipped = bool(judged and judged.fast)
        self.parity_note = f"parity skipped, {judged.why}" if skipped and judged else ""
        failed = self.before_and_parity(skipped)
        if failed:
            return self.stopped(*failed)
        parity = "skipped" if skipped else "identical"
        failed_check = self.steps([f"git add {' '.join(self.consumer.paths)}", *self.consumer.check])
        return self.stopped(failed_check, parity, "fails") if failed_check else self.commit_and_land(parity)

    def before_and_parity(self, skipped: bool) -> Optional[Tuple[Failure, str]]:
        """The failure and the parity column of the first of before, pin that failed, else of the parity steps (none when skipped).
        The parity steps ALL run, whatever one of them says: a release's gaps show together, not one CI round each."""
        for scripts in (self.consumer.before, self.pin_steps()):
            failed = self.steps(scripts)
            if failed:
                return failed, "-"
        failed = None if skipped else self.parity_steps()
        return (failed, "differs") if failed else None

    def parity_steps(self) -> Optional[Failure]:
        """Every parity row run in order; one Failure that names each failed step's verdict and every UNEXPLAINED line, None when all passed."""
        outcomes = [self.outcome(text) for text in self.consumer.parity]
        summary = parity_summary(outcomes)
        return Failure(*summary) if summary else None

    def outcome(self, text: str) -> StepOutcome:
        failed = self.step(text)
        label = fill_row(text, self.run.tag, self.run.folder, self.tree, self.consumer.expected).splitlines()[0][:80]
        return StepOutcome(label, failed.code, failed.report.splitlines()[0], failed.output or failed.report) if failed else StepOutcome(label, 0)

    def judge_diff(self) -> Optional[Judgement]:
        """What the library's diff from the pin to the tag touches, said once; None (full parity, the safe side) when no class table was
        given or the diff cannot be read."""
        name, label = self.consumer.name, f"{self.pin}..{self.run.tag}"
        if not self.run.classes:
            return None
        got = self.host.library_changes(self.run.library_url, self.pin, self.run.tag, f"{self.run.folder}/library-diff.git")
        try:
            if got.code != 0:
                raise ValueError(f"git rc {got.code}: {tail(got.text, 2)}")
            changed, tree, version = bump_paths.split_changes(got.out)
            judged = bump_paths.judge(changed, tree, self.run.classes, version)
        except ValueError as error:
            self.say(f"{name}: full parity: cannot read the library diff {label}: {error}")
            return None
        self.say(f"{name}: {'parity skipped' if judged.fast else 'full parity'}: {label}: {judged.why}")
        return judged

    def script(self, text: str, cwd: str, seconds: float) -> Reply:
        filled = fill_row(text, self.run.tag, self.run.folder, self.tree, self.consumer.expected)
        return self.host.script(filled, cwd, seconds, self.run.scratch)

    def read_pin(self) -> "str | Row":
        reply = self.script(bump_plan.read_pin_command(self.consumer), self.consumer.repo, PIN_LIMIT)
        pin = bump_plan.current_pin(self.consumer, reply.out, self.run.commits) if reply.code == 0 else None
        return pin or Row(self.consumer.name, "unread", result=f"cannot read the pin (rc {reply.code}): {tail(reply.text, 3)}")

    def start(self) -> Optional[Row]:
        """The run folder and the worktree; None when both are made."""
        name = self.consumer.name
        length = fork_socket_length(self.run.scratch)
        if length > SOCKET_PATH_LIMIT:
            return Row(name, "stopped", self.pin, result=f"scratch {self.run.scratch} would put sbt's fork socket at {length} bytes, over "
                                                         f"{SOCKET_PATH_LIMIT} (Unix domain path too long)")
        made = self.host.make_folder(self.run.scratch)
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
        started = self.now()
        left = self.run.deadline - started
        label = fill_row(text, self.run.tag, self.run.folder, self.tree, self.consumer.expected).splitlines()[0][:80]
        if left <= 0:
            return Failure(f"{label}: the repository's deadline passed", TIMED_OUT)
        self.say(f"{self.consumer.name}: {label}")
        done = self.script(text, self.tree, left)  # a step's bound is what is left of the consumer's `timeout`, no shorter cap
        if done.code == TIMED_OUT:
            return Failure(f"{label}: STEP timed out after {int(self.now() - started)} s (bound: the consumer's timeout, {int(left)} s left when it started)\n{tail(done.text)}", done.code, done.text)
        return None if done.code == 0 else Failure(f"{label}: rc {done.code}\n{tail(done.text)}", done.code, done.text)

    def stopped(self, failure: Failure, parity: str, checks: str = "-") -> Row:
        """`unread` when the failing step itself answered `could not tell` (2), else `stopped`; the worktree is left."""
        self.say(f"{self.consumer.name}: STOPPED at {failure.report}\n  worktree left at {self.tree}")
        status = "unread" if failure.code == COULD_NOT_TELL else "stopped"
        return Row(self.consumer.name, status, f"{self.pin} -> {self.run.tag}", parity, checks,
                   f"{failure.report.splitlines()[0]} (worktree {self.tree})")

    def commit_and_land(self, parity: str) -> Row:
        c, tag = self.consumer, self.run.tag
        pins = f"{self.pin} -> {tag}"
        message = bump_plan.commit_message(c, tag, self.pin, self.parity_note)
        done = self.host.git(["commit", "--quiet", "-F", "-", "--", *c.paths], self.tree, COMMIT_LIMIT, message)
        sha = self.host.git(["rev-parse", "--short", "HEAD"], self.tree, SHORT).out.strip()
        if done.code != 0:
            return Row(c.name, "stopped", pins, parity, "ok", f"commit refused: {tail(done.text, 5)} (worktree {self.tree})")
        return self.landed(pins, sha, parity) if self.run.land else Row(
            c.name, "done", pins, parity, "ok", f"committed {sha}; land: {bump_plan.land_hint(c, self.tree)}")

    def landed(self, pins: str, sha: str, parity: str) -> Row:
        failed = self.steps(self.consumer.land)
        if failed:
            return Row(self.consumer.name, "stopped", pins, parity, "ok",
                       f"commit {sha}, landing stopped at {failed.report.splitlines()[0]} (worktree {self.tree})")
        return Row(self.consumer.name, "done", pins, parity, "ok", f"landed {sha}")
