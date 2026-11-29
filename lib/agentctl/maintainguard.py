# agentctl, part `maintainguard`: one section of the maintain pass run guarded: a failure is a line of the log, never the end of the pass
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Callable


def guarded(verb: str, step: Callable[[], None]) -> None:
    """Run one section of the pass; a failure is a line of the log, never the end of the pass."""
    try:
        step()
    except (Exception, SystemExit) as e:
        print(f"  could not {verb} ({str(e)[:160]})")
