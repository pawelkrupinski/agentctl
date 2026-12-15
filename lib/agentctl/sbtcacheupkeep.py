# agentctl, part `sbtcacheupkeep`: the upkeep's sbt cache step: the cache as configured (path, days, GB), pruned, said in one line
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Callable
from agentctl.clock import wall_epoch
from agentctl.govknobs import knob_sbt_cache_max_age_days, knob_sbt_cache_max_gb, knob_sbt_cache_path
from agentctl.sbtcachefiles import DiskSbtCacheFiles
from agentctl.sbtcacheprune import SbtCacheFiles, prune_line, prune_sbt_cache


SbtCacheFactory = Callable[[], SbtCacheFiles]  # what the upkeep is handed to open the cache: the disk one, or a test's


def disk_sbt_cache() -> SbtCacheFiles:
    """The configured cache directory on the disk (a test hands the upkeep its own factory instead)."""
    return DiskSbtCacheFiles(knob_sbt_cache_path())


def prune_sbt_cache_line(files: SbtCacheFiles, now: float) -> str:
    """The cache pruned to the configured bounds at `now` (read once by the caller): the upkeep's line saying what it freed."""
    days, gb = knob_sbt_cache_max_age_days(), knob_sbt_cache_max_gb()
    return prune_line(prune_sbt_cache(files, now, days, int(gb * 1e9)), days, gb)


def sbt_cache_upkeep_line(open_cache: SbtCacheFactory) -> str:
    """The upkeep's step: the cache opened, pruned at the clock's one read, its line."""
    return prune_sbt_cache_line(open_cache(), wall_epoch())
