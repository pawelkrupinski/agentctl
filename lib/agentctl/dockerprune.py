# agentctl, part `dockerprune`: the upkeep's Docker image prune: THE DECISION (pure: the knob -> the argv, or none; a reply -> the line), the port the command runs through, its in-memory fake
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-12-15: Docker images grew without bound on the laptop (23 GB pruned by hand). The upkeep runs exactly
# `docker image prune -a -f --filter until=<N*24>h`: images only, never a volume (a volume may hold a database), a container,
# a network or the build cache.

import re
from dataclasses import dataclass
from typing import Callable, Protocol, Sequence

DOCKER_TIMEOUT = 300  # s the one docker call may take (a prune of many images is slow, a hung daemon never blocks the upkeep)
NOT_FOUND, TIMED_OUT = 127, 124  # the returncodes the adapter reports for a missing docker binary and a call past its bound
UNREACHABLE_MARKERS = ("cannot connect to the docker daemon", "is the docker daemon running", "docker.sock", "docker: not found")


@dataclass(frozen=True)
class DockerReply:
    """What one docker command answered: its exit code and both streams (the adapter's mapping of a missing binary or a timeout is a code)."""
    returncode: int
    stdout: str
    stderr: str


class DockerRunner(Protocol):
    """The docker command line as a leaf: the prune runs its one argv through it (CliDockerRunner, FakeDockerRunner)."""

    def run(self, argv: Sequence[str], timeout: float) -> DockerReply:
        ...


def prune_argv(days: float) -> tuple[str, ...] | None:
    """The one command the upkeep runs for images unused more than `days` days; None when the knob is 0 or less (off)."""
    if days <= 0:
        return None
    return ("docker", "image", "prune", "-a", "-f", "--filter", f"until={round(days * 24)}h")


def prune_reply_line(reply: DockerReply, days: float) -> str:
    """The upkeep's line for what docker answered: space freed, quietly skipped (no docker, no daemon), or the failure."""
    text = (reply.stderr + reply.stdout).lower()
    if reply.returncode == NOT_FOUND or any(m in text for m in UNREACHABLE_MARKERS):
        return "docker: not running, skipped"
    if reply.returncode == TIMED_OUT:
        return f"docker: image prune timed out after {DOCKER_TIMEOUT} s"
    if reply.returncode != 0:
        return f"docker: image prune failed (exit {reply.returncode}: {(reply.stderr or reply.stdout).strip()[-160:]})"
    reclaimed = re.search(r"Total reclaimed space:\s*(\S+)", reply.stdout)
    return f"docker: pruned images unused for {days:g} days, {reclaimed.group(1) if reclaimed else '0B'} freed"


def prune_docker_images(runner: DockerRunner, days: float) -> str:
    """Decide, run the one command through the port, say it in one line."""
    argv = prune_argv(days)
    if argv is None:
        return "docker: image prune off"
    return prune_reply_line(runner.run(argv, DOCKER_TIMEOUT), days)


class FakeDockerRunner:
    """The port's fake: records every argv and answers with `answer` (a reply, or a function of the argv)."""

    def __init__(self, answer: DockerReply | Callable[[Sequence[str]], DockerReply]) -> None:
        self.answer = answer
        self.calls: list[tuple[str, ...]] = []
        self.timeouts: list[float] = []

    def run(self, argv: Sequence[str], timeout: float) -> DockerReply:
        self.calls.append(tuple(argv))
        self.timeouts.append(timeout)
        return self.answer(argv) if callable(self.answer) else self.answer
