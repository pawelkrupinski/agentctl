# agentctl, part `maintaincache`: the cache expired: files older than their days under the state root, the dead reds' dirs, the tree tags
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from contextlib import suppress
from typing import Any
from agentctl.statefile import read_record
from agentctl.clock import wall_epoch
from agentctl.tickknobs import knob_cache_expire_days
import glob
from agentctl.allowedpaths import allowed_path
import shutil
from agentctl.entryfiles import decided_entry_files
from agentctl.paths import state_root


CACHE_EXPIRE_FILES = (("", ("agentctl-land-*", "phase2-apply-*.log")), ("sbt-dumps", ("*",)),
                      (os.path.join("reds", "baseline"), ("*.json",)), (os.path.join("reds", "baseline-out"), ("*",)))


def _newest_mtime(path: str) -> float | None:
    """The newest mtime in the tree at path (itself included), None when path cannot be read."""
    try:
        newest = os.lstat(path).st_mtime
    except OSError:
        return None
    for dp, dns, fns in os.walk(path):
        for n in dns + fns:
            with suppress(OSError):
                newest = max(newest, os.lstat(os.path.join(dp, n)).st_mtime)
    return newest


def _lstat_mtime(path: str) -> float | None:
    try:
        return os.lstat(path).st_mtime
    except OSError:
        return None


def _fixer_running(red_dir: str) -> bool:
    """Whether a fixer record of the red run's directory has not ended."""
    records = (read_record(f) for f in glob.glob(os.path.join(glob.escape(red_dir), "fixer*.json")))
    return any(r and not r.get("ended") for r in records)


def is_older(mtime: float | None, cutoff: float) -> bool:
    """Whether `mtime` (None: unreadable) is before `cutoff`."""
    return mtime is not None and mtime < cutoff


def is_expired_file(mtime: float | None, is_dir: bool, cutoff: float) -> bool:
    """Whether a file (not a directory) last touched at `mtime` (None: unreadable) is older than `cutoff`."""
    return not is_dir and is_older(mtime, cutoff)


def is_red_run_dir(name: str, is_link: bool, is_dir: bool) -> bool:
    """Whether an entry of reds/ is a red run's directory: a real directory named by the run's number."""
    return is_dir and not is_link and name.isdigit()


class CacheExpiry:
    """One pass over the state root: a method per kind of entry (the files by pattern, the red runs' dirs, the internal-tree
    tags), each dropping what is older than the cutoff -- or, dry, only naming it."""

    def __init__(self, root: str, days: float, cutoff: float, dry_run: bool, store: Any = None) -> None:
        self.root, self.days, self.cutoff, self.dry_run = root, days, cutoff, dry_run
        self.store = store if store is not None and not store.needs_token else None  # a remote store is no local item reader
        self.gone: list[tuple[str, str]] = []

    def _inside(self, p: str) -> bool:
        parent = os.path.realpath(os.path.dirname(p))
        return parent.startswith(self.root + os.sep) or parent == self.root

    def drop(self, p: str, why: str) -> None:
        if not self._inside(p) or not allowed_path(p):
            return
        with suppress(OSError):
            if not self.dry_run:
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                else:
                    os.unlink(p)
            self.gone.append((p, why))

    def files(self) -> None:
        patterns = [(os.path.join(self.root, sub), pat) for sub, pats in CACHE_EXPIRE_FILES for pat in pats]
        for p in (p for d, pat in patterns for p in glob.glob(os.path.join(glob.escape(d), pat))):
            if is_expired_file(_lstat_mtime(p), os.path.isdir(p), self.cutoff):
                self.drop(p, f"older than {self.days:g} days")

    def entry_files(self) -> None:
        """The queue directories' entry files of decided changes, untouched for the window (ci-runner kept 1,897 from before
        the item became the only record)."""
        for p in decided_entry_files(os.path.join(self.root, "waiting"), self.cutoff, self.store):
            self.drop(p, f"entry file of a decided change, untouched for {self.days:g} days")

    def red_dirs(self) -> None:
        for p in glob.glob(os.path.join(glob.escape(os.path.join(self.root, "reds")), "[0-9]*")):
            if is_red_run_dir(os.path.basename(p), os.path.islink(p), os.path.isdir(p)) and self._idle(p):
                self.drop(p, f"red run dir, untouched for {self.days:g} days, no fixer running")

    def _idle(self, p: str) -> bool:
        """Whether the red run directory p is untouched since the cutoff and has no fixer running."""
        return is_older(_newest_mtime(p), self.cutoff) and not _fixer_running(p)

    def tree_tags(self) -> None:
        for p in glob.glob(os.path.join(glob.escape(os.path.join(self.root, "internal-trees")), "*.json")):
            m = _lstat_mtime(p)
            if m is None or m >= self.cutoff:
                continue
            tree = (read_record(p) or {}).get("path")
            if not tree or (allowed_path(tree) and not os.path.exists(tree)):  # a protected path is never stat'ed
                self.drop(p, "internal-tree tag of a gone worktree")


def _real_root(root: str | None) -> str:
    """The cache root given, else the state root, with links resolved."""
    return os.path.realpath(root or state_root())


def _now_or_wall(now: float | None) -> float:
    """The time given, else the wall clock's."""
    return wall_epoch() if now is None else now


def expire_cache(root: str | None = None, days: float | None = None, now: float | None = None,
                 dry_run: bool = False, store: Any = None) -> list[tuple[str, str]]:
    """[(path, why)] of what this pass removed (or, dry_run, would remove) under the state root."""
    root = _real_root(root)
    days = knob_cache_expire_days() if days is None else days
    if not allowed_path(root):
        return []
    expiry = CacheExpiry(root, days, _now_or_wall(now) - days * 86400, dry_run, store)
    expiry.files()
    expiry.red_dirs()
    expiry.tree_tags()
    expiry.entry_files()
    return expiry.gone
