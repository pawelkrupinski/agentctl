# agentctl, part `keeperregistry`: kept servers' files and their stop commands (any project's; movies' sbt-warm)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import contextlib
import fcntl
import glob
import itertools
import os
import subprocess
from dataclasses import dataclass
from typing import Generator

from agentctl.govknobs import GOV_STOP_MAX, knob_keeper_dir
from agentctl.procrunner import process_runner
from agentctl.sbtprocess import sbt_warm_state


@dataclass(frozen=True)
class StopCommand:
    """How one kept server is stopped: the argv run in its checkout (empty: none, `missing` says why), its name in the
    log, and what it is called."""
    argv: tuple[str, ...]
    name: str
    server: str
    missing: str = ""


def keeper_root_files() -> list[str]:
    """Every kept server's P.root, in the keeper directory (agentctl.toml `keeper_dir`) and movies' sbt-warm's."""
    dirs = dict.fromkeys((knob_keeper_dir(), sbt_warm_state()))
    return list(itertools.chain.from_iterable(glob.glob(os.path.join(d, "*.root")) for d in dirs))


def _named_stop(path: str) -> StopCommand:
    """P.stop's command, one argument a line."""
    name = os.path.basename(path)
    try:
        with open(path) as f:
            argv = tuple(line for line in f.read().splitlines() if line)
    except (OSError, ValueError):
        argv = ()
    return StopCommand(argv, name, "kept server", f"{name} names no command")


def _sbt_warm_stop(root: str) -> StopCommand:
    script = os.path.join(root, "scripts", "sbt-warm")
    argv = (script, "--stop", "--root") if os.access(script, os.X_OK) else ()
    return StopCommand(argv, "sbt-warm --stop", "sbt server", "no stop command (no P.stop, no scripts/sbt-warm)")


def stop_command(root: str, prefix: str) -> StopCommand:
    """P.stop's command; without a P.stop, the checkout's `scripts/sbt-warm --stop --root`."""
    path = prefix + ".stop"
    return _named_stop(path) if os.path.exists(path) else _sbt_warm_stop(root)


def _exit_text(name: str, returncode: int, output: str) -> str | None:
    return f"{name} failed (exit {returncode}): {output.strip()[-160:]}" if returncode else None


def _run(stop: StopCommand, root: str) -> str | None:
    try:
        r = process_runner().run(list(stop.argv), cwd=root, capture_output=True, text=True, timeout=GOV_STOP_MAX,
                                 stdin=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired, OSError) as e:
        return f"{stop.name} could not run: {e}"
    return _exit_text(stop.name, r.returncode, r.stderr or r.stdout or "")


def run_stop(stop: StopCommand, root: str) -> str | None:
    """Why the command did not stop the server of root (there is none, it could not run or ran past GOV_STOP_MAX, or it
    exited non-zero), or None."""
    return _run(stop, root) if stop.argv else stop.missing


@contextlib.contextmanager
def held_busy(prefix: str) -> Generator[bool, None, None]:
    """P.busy locked exclusively for the body, so no call starts under a stop; False when a call holds it."""
    with open(prefix + ".busy", "a+") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
