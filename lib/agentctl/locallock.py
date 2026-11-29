# agentctl, part `locallock`: the lock the local checks of main run under
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import contextlib
from agentctl.filelock import FileLock
from agentctl.paths import reds_dir


@contextlib.contextmanager
def local_lock():
    """One writer of reds/local.json at a time."""
    with FileLock(reds_dir("local.lock")):
        yield


def recheck_lock() -> FileLock:
    """The lock one recheck at a time takes across processes (the processor's and a `red patrol`)."""
    return FileLock(reds_dir("local", "recheck.lock"))
