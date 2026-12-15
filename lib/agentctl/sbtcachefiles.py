# agentctl, part `sbtcachefiles`: the real sbt cache directory behind the prune's port: lists the cas and ac trees, deletes one file of them
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import stat
from agentctl.statefile import note_failure, unlink_file
from agentctl.sbtcacheprune import SBT_CACHE_TREES, CacheEntry, is_in_cache


class DiskSbtCacheFiles:
    """The cache under `root` on the disk. Symlinks are never followed or deleted through: a listing holds regular files only,
    and a deletion resolves the file's directory and refuses what lies outside the cache's trees."""

    def __init__(self, root: str) -> None:
        self.root = os.path.realpath(os.path.expanduser(root))

    def entries(self) -> list[CacheEntry]:
        paths = (os.path.join(dirpath, name) for tree in SBT_CACHE_TREES
                 for dirpath, _dirs, names in os.walk(os.path.join(self.root, tree), followlinks=False) for name in names)
        return [entry for entry in map(self._entry, paths) if entry]

    @staticmethod
    def _entry(path: str) -> CacheEntry | None:
        """The regular file at path as an entry; None for a symlink, a directory, or a file gone since the walk."""
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return None
        except OSError as e:
            note_failure(f"sbt cache file unreadable: {path}", e)
            return None
        return CacheEntry(path, st.st_size, st.st_mtime) if stat.S_ISREG(st.st_mode) else None

    def delete(self, path: str) -> bool:
        real_dir = os.path.realpath(os.path.dirname(path))
        if not is_in_cache(self.root, os.path.join(real_dir, os.path.basename(path))):
            return False
        return unlink_file(path)
