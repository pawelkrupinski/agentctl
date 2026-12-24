# agentctl, part `sbtcacheupkeep`: the upkeep's sbt cache step: the caches as configured (paths, days, GB), each pruned, each said in one line
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-12-24: bitcashier's builds keep their own sbt 2 cache on the no-log volume (core's gov-sbt sets
# SBT_JOB_CACHE_DIRECTORY, build.sbt makes it Global / localCacheDirectory): 184 GB, the same cas/ac layout, never pruned.
# One prune over every configured root, each to the same bounds: a blob gone is only a cache miss, sbt builds it again.

from typing import Callable, Sequence
from agentctl.clock import wall_epoch
from agentctl.govknobs import knob_sbt_cache_max_age_days, knob_sbt_cache_max_gb, knob_sbt_cache_paths
from agentctl.sbtcachefiles import DiskSbtCacheFiles
from agentctl.sbtcacheprune import SbtCacheFiles, prune_line, prune_sbt_cache


SbtCacheFactory = Callable[[], Sequence[SbtCacheFiles]]  # what the upkeep is handed to open the caches: the disk ones, or a test's


def disk_sbt_caches() -> list[SbtCacheFiles]:
    """The configured cache directories on the disk (a test hands the upkeep its own factory instead)."""
    return [DiskSbtCacheFiles(path) for path in knob_sbt_cache_paths()]


def prune_sbt_cache_lines(caches: Sequence[SbtCacheFiles], now: float) -> list[str]:
    """Every cache pruned to the configured bounds at `now` (read once by the caller): a line each saying what it freed."""
    days, gb = knob_sbt_cache_max_age_days(), knob_sbt_cache_max_gb()
    return [prune_line(files.root, prune_sbt_cache(files, now, days, int(gb * 1e9)), days, gb) for files in caches]


def sbt_cache_upkeep_lines(open_caches: SbtCacheFactory) -> list[str]:
    """The upkeep's step: the caches opened, pruned at the clock's one read, their lines."""
    return prune_sbt_cache_lines(open_caches(), wall_epoch())
