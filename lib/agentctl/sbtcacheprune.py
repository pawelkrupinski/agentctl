# agentctl, part `sbtcacheprune`: the bounded prune of sbt 2's local build cache (the upkeep's): THE DECISION (pure: a listing, now and the bounds -> the paths to delete), the port it reads and deletes through, its in-memory fake
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-12-15: ~/Library/Caches/sbt/v2 (`cas`, content-addressed blobs, and `ac`, the action cache beside it) reached 186 GB;
# nothing evicts it and the disk fell under WD's floor. An `ac` entry whose blob is gone is only a cache miss (sbt rebuilds),
# so both trees are pruned by one rule: older than the age bound, then oldest first until the total is within the size cap.

import posixpath
from dataclasses import dataclass
from typing import Protocol

SBT_CACHE_TREES = ("cas", "ac")  # the cache directories the prune reads, under the cache root: nothing else is ever listed or deleted


@dataclass(frozen=True)
class CacheEntry:
    """One file of the cache: its path, its bytes and when it was last modified (epoch seconds)."""
    path: str
    size: int
    mtime: float


@dataclass(frozen=True)
class PruneResult:
    """What a prune did: the entries deleted, their bytes, and the paths refused (outside the cache, or not deleted)."""
    deleted: int
    freed_bytes: int
    refused: tuple[str, ...]


class SbtCacheFiles(Protocol):
    """The cache directory as files: the leaf the prune reads and deletes through (DiskSbtCacheFiles, InMemorySbtCacheFiles)."""
    root: str

    def entries(self) -> list[CacheEntry]:
        """Every file under the root's cas and ac trees."""
        ...

    def delete(self, path: str) -> bool:
        """Delete one file of the cache; False, and nothing touched, for a path outside the cache's trees."""
        ...


def is_in_cache(root: str, path: str) -> bool:
    """Whether `path` is a file inside one of the root's cache trees (cas, ac): the one guard every deletion passes."""
    clean_root, clean = posixpath.normpath(root), posixpath.normpath(path)
    return any(clean.startswith(posixpath.join(clean_root, tree) + "/") for tree in SBT_CACHE_TREES)


def plan_prune(entries: list[CacheEntry], now: float, max_age_days: float, max_bytes: int) -> list[str]:
    """The paths to delete: every entry older than `max_age_days` (an entry exactly that old stays), then, oldest first,
    as many of the rest as bring the total to `max_bytes` or less."""
    cutoff = now - max_age_days * 86400
    old = [e for e in entries if e.mtime < cutoff]
    kept = sorted((e for e in entries if e.mtime >= cutoff), key=lambda e: (e.mtime, e.path))
    over = sum(e.size for e in kept) - max_bytes
    evicted: list[CacheEntry] = []
    for e in kept:
        if over <= 0:
            break
        evicted.append(e)
        over -= e.size
    return [e.path for e in old + evicted]


def prune_sbt_cache(files: SbtCacheFiles, now: float, max_age_days: float, max_bytes: int) -> PruneResult:
    """Read the listing once, decide, delete what the plan names (a path outside the cache is refused, never deleted)."""
    listed = files.entries()
    size_of = {e.path: e.size for e in listed}
    deleted, freed, refused = 0, 0, []
    for path in plan_prune(listed, now, max_age_days, max_bytes):
        if is_in_cache(files.root, path) and files.delete(path):
            deleted += 1
            freed += size_of[path]
        else:
            refused.append(path)
    return PruneResult(deleted, freed, tuple(refused))


def prune_line(root: str, result: PruneResult, max_age_days: float, max_gb: float) -> str:
    """The upkeep's line for one cache's prune: what it freed (or that it found nothing past the bounds)."""
    if not result.deleted and not result.refused:
        return f"sbt cache {root}: within its bounds ({max_age_days:g} days, {max_gb:g} GB)"
    said = f"sbt cache {root}: pruned {result.deleted} file(s), {result.freed_bytes / 1e9:.2f} GB freed (bounds {max_age_days:g} days, {max_gb:g} GB)"
    return said + (f"; {len(result.refused)} refused" if result.refused else "")


class InMemorySbtCacheFiles:
    """The cache as a dict of path -> (size, mtime): the leaf's fake, holding the same guard as the disk one."""

    def __init__(self, root: str, files: dict[str, tuple[int, float]]) -> None:
        self.root = root
        self.files = dict(files)

    def entries(self) -> list[CacheEntry]:
        return [CacheEntry(p, size, mtime) for p, (size, mtime) in self.files.items() if is_in_cache(self.root, p)]

    def delete(self, path: str) -> bool:
        if not is_in_cache(self.root, path) or path not in self.files:
            return False
        del self.files[path]
        return True
