# agentctl, part `sbtcachefiles`: the real sbt cache directory behind the prune's port: lists the cas and ac trees, deletes one file of them
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.statefile import note_failure, unlink_file
from agentctl.sbtcacheprune import SBT_CACHE_TREES, CacheEntry, is_in_cache


class DiskSbtCacheFiles:
    """The cache under `root` on the disk. Symlinks are never followed or deleted through: a listing holds regular files only,
    and a deletion resolves the file's directory and refuses what lies outside the cache's trees."""

    def __init__(self, root: str) -> None:
        self.root = os.path.realpath(os.path.expanduser(root))

    def entries(self) -> list[CacheEntry]:
        out = []
        for tree in SBT_CACHE_TREES:
            for dirpath, _dirs, names in os.walk(os.path.join(self.root, tree), followlinks=False):
                for name in names:
                    path = os.path.join(dirpath, name)
                    try:
                        st = os.lstat(path)
                    except FileNotFoundError:
                        continue  # gone since the walk: nothing to prune
                    except OSError as e:
                        note_failure(f"sbt cache file unreadable: {path}", e)
                        continue
                    if os.path.isfile(path) and not os.path.islink(path):
                        out.append(CacheEntry(path, st.st_size, st.st_mtime))
        return out

    def delete(self, path: str) -> bool:
        real_dir = os.path.realpath(os.path.dirname(path))
        if not is_in_cache(self.root, os.path.join(real_dir, os.path.basename(path))):
            return False
        return unlink_file(path)
