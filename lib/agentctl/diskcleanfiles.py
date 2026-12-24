# agentctl, part `diskcleanfiles`: the real disk behind the disk cleanup's port: lists a root's entries, deletes one, reads the free space, runs a cleaner
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import shutil
import stat
import subprocess
import sys
from typing import Mapping, Sequence
from agentctl.core import HOME
from agentctl.diskclean import NOT_FOUND, TIMED_OUT, CommandReply, Entry, Host, is_child
from agentctl.govknobs import knob_disk_path
from agentctl.procrunner import ProcessRunner
from agentctl.statefile import note_failure
from agentctl.storeknobs import knob_scratch
from agentctl.testtmp import user_temp_dir


def _tree_facts(path: str, st: os.stat_result) -> tuple[int, float]:
    """The bytes and the newest mtime of the tree at path (itself included), never following a link."""
    size, newest = st.st_size, st.st_mtime
    for dirpath, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            try:
                inner = os.lstat(os.path.join(dirpath, name))
            except FileNotFoundError:  # gone since the walk listed it
                continue
            newest = max(newest, inner.st_mtime)
            size += inner.st_size if stat.S_ISREG(inner.st_mode) else 0
    return size, newest


CLEANER_PATHS = ("/opt/homebrew/bin", "/nix/var/nix/profiles/default/bin", "/usr/bin", "/bin")  # where the laptop's cleaners
# (and npm's node) live: launchd starts the processor with a bare PATH


def cleaner_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The environment a cleaner runs in: the process's, its PATH extended by CLEANER_PATHS, Homebrew never auto-updating."""
    path = [p for p in environ.get("PATH", "").split(":") if p]
    return {**environ, "PATH": ":".join(dict.fromkeys(path + list(CLEANER_PATHS))), "HOMEBREW_NO_AUTO_UPDATE": "1"}


class DiskOnHost:
    """This host's disk. A listing holds real directories and regular files only (a link, a socket or a fifo is never
    listed); an entry whose own mtime is after the cutoff is not walked. A deletion resolves the entry's directory and
    refuses what is not directly under the root; a directory goes with rmtree, which removes a link inside, never its
    target. Cleaners run through the process runner it is handed, bounded."""

    def __init__(self, runner: ProcessRunner, free_path: str) -> None:
        self.runner, self.free_path = runner, free_path

    def entries(self, root: str, cutoff: float) -> list[Entry]:
        try:
            listed = list(os.scandir(root))
        except OSError:
            return []
        return [e for e in (self._entry(d.path, cutoff) for d in listed) if e]

    @staticmethod
    def _entry(path: str, cutoff: float) -> Entry | None:
        try:
            st = os.lstat(path)
        except OSError:
            return None
        if stat.S_ISREG(st.st_mode):
            return Entry(path, st.st_size, st.st_mtime, st.st_uid)
        if not stat.S_ISDIR(st.st_mode):
            return None
        if st.st_mtime >= cutoff:
            return Entry(path, 0, st.st_mtime, st.st_uid)
        size, newest = _tree_facts(path, st)
        return Entry(path, size, newest, st.st_uid)

    def delete(self, root: str, path: str) -> bool:
        real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
        if not is_child(os.path.realpath(root), real):
            return False
        try:
            if stat.S_ISDIR(os.lstat(real).st_mode):
                shutil.rmtree(real)
            else:
                os.unlink(real)
            return True
        except OSError as e:
            note_failure(f"disk cleanup could not remove {real}", e)
            return False

    def free_bytes(self) -> int:
        try:
            return shutil.disk_usage(self.free_path).free
        except OSError:
            return 0

    def run(self, argv: Sequence[str], timeout: float) -> CommandReply:
        try:
            r = self.runner.run(list(argv), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                                env=cleaner_env(os.environ))
        except FileNotFoundError:
            return CommandReply(NOT_FOUND, "")
        except subprocess.TimeoutExpired:
            return CommandReply(TIMED_OUT, "")
        return CommandReply(r.returncode, ((r.stderr or "") + (r.stdout or "")).strip()[-200:])


def host_disk(runner: ProcessRunner) -> DiskOnHost:
    """This host's disk, its free space read where the disk checks read it."""
    return DiskOnHost(runner, knob_disk_path() or HOME)


def this_host() -> Host:
    """This process's host facts, read once per pass; its own Claude scratchpad ($AGENTCTL_SCRATCH) is never deleted."""
    scratch = knob_scratch()
    keep = (os.path.dirname(os.path.normpath(scratch)),) if scratch else ()
    return Host(sys.platform, HOME, os.getuid(), os.path.normpath(user_temp_dir()), keep)
