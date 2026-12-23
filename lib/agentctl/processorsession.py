# agentctl, part `processorsession`: what a processor holds for its loop: its ownership of the repository and its token drop
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import contextlib
from collections.abc import Generator
from typing import Any, Callable, NamedTuple
from agentctl.clones import clone_shared
from agentctl.core import SHORT, attempt
from agentctl.repos import slug
from agentctl.waitingdir import waiting_state
from agentctl.storetoken import IN_PROCESSOR
from agentctl.processorlink import TokenDrop, processor_owned
from agentctl.ports import TimeSource


class ProcessorSession(NamedTuple):
    """What the processor holds for its loop: the state directory, the repository's slug, its ownership, its token drop and
    the argv it re-execs with."""
    d: str
    o_r: str
    own: Any
    drop: Any
    argv: list[str]


@contextlib.contextmanager
def processor_session(repo: str, clock: TimeSource, once: bool, service: bool) -> Generator[ProcessorSession | None, None, None]:
    """The processor's ownership of `repo` and its token drop, held for the loop and released after it; None when another
    processor owns it."""
    d, _c, _wt = waiting_state(repo)
    own = processor_owned(d, repo)
    if not own.acquire(clock.time()):
        yield None
        return
    argv = ["waiting", "run", "--repo", repo] + (["--once"] if once else []) + (["--service"] if service else [])
    with contextlib.ExitStack() as stack:
        stack.callback(own.release)
        o_r = attempt(lambda: slug(repo), SHORT["movies"], catch=(Exception, SystemExit))
        IN_PROCESSOR[0] = True
        drop = TokenDrop(d, o_r, clock).open()
        stack.callback(drop.close)
        yield ProcessorSession(d, o_r, own, drop, argv)


def clone_shared_step(repo: str) -> Callable[[Callable[[], Any]], Callable[[], Any]]:
    """A step that uses the clone holds it shared: a repair's swap waits for it."""
    def shared(fn: Callable[[], Any]) -> Callable[[], Any]:
        def run() -> Any:
            with clone_shared(repo):
                return fn()
        return run
    return shared
