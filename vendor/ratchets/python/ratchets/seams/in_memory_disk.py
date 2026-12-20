"""The in-memory `Disk` of seams/tool_files.py (its contract suite, tool_files_test.py, holds it to the real one's rules):
a dict of files and a set of directories, a write stamped by the injected clock."""
from __future__ import annotations

import io
import os
from typing import BinaryIO, Callable, Dict, Iterable, Iterator, List, Optional, Set, TypeVar

T = TypeVar("T")
Ignore = Callable[[str, List[str]], Iterable[str]]


class MemoryWriter(io.BytesIO):
    """What an in-memory file's writer holds: the bytes land in the disk when it is closed."""

    def __init__(self, disk: "InMemoryDisk", path: str) -> None:
        super().__init__()
        self.disk, self.path = disk, path

    def close(self) -> None:
        if not self.closed:
            self.disk.write(self.path, self.getvalue())
        super().close()


class InMemoryDisk:
    """A dict of files and a set of directories; a write stamped by the injected clock (`now`)."""

    def __init__(self, now: Callable[[], float] = lambda: 0.0) -> None:
        self.now = now
        self.files: Dict[str, bytes] = {}
        self.stamps: Dict[str, float] = {}
        self.directories: Set[str] = {os.sep}
        self.links: Set[str] = set()  # the paths that are symbolic links (a test marks one: the disk makes none itself)
        self.modes: Dict[str, int] = {}  # the permission bits a replacement named (a file never given one reads 0o644)
        self.link_targets: Dict[str, str] = {}  # the links `symlink` made, each with the text it holds (never followed: a dangling one)
        self.sockets: Set[str] = set()  # the paths that are unix sockets (a test marks one: the disk makes none itself)
        self.scratches = 0

    def read(self, path: str) -> bytes:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def lines(self, path: str, errors: str) -> Iterator[str]:
        yield from self.read(path).decode("utf-8", errors=errors).splitlines(keepends=True)

    def write(self, path: str, data: bytes) -> None:
        if os.path.dirname(path) not in self.directories:
            raise FileNotFoundError(path)
        if path in self.directories:
            raise IsADirectoryError(path)
        self.files[path] = bytes(data)
        self.stamps[path] = self.now()
        self.modes.pop(path, None)  # a fresh write has the default mode; `replace` names one after it

    def writer(self, path: str) -> BinaryIO:
        self.write(path, b"")
        return MemoryWriter(self, path)

    def append(self, path: str, data: bytes) -> None:
        self.write(path, self.files.get(path, b"") + data)

    def replace(self, path: str, data: bytes, mode: Optional[int]) -> None:
        self.write(path, data)
        if mode is not None:
            self.modes[path] = mode

    def make_directories(self, path: str) -> None:
        while path not in self.directories:
            if path in self.files:
                raise FileExistsError(path)
            self.directories.add(path)
            path = os.path.dirname(path)

    def claim_directory(self, path: str) -> bool:
        if self.kind(path) is not None or self.kind(os.path.dirname(path)) != "directory":
            return False
        self.directories.add(path)
        return True

    def kind(self, path: str) -> Optional[str]:
        return "file" if path in self.files else "directory" if path in self.directories else None

    def is_link(self, path: str) -> bool:
        return path in self.links

    def is_socket(self, path: str) -> bool:
        return path in self.sockets

    def symlink(self, target: str, path: str) -> None:
        if os.path.dirname(path) not in self.directories:
            raise FileNotFoundError(path)
        if self.kind(path) is not None or path in self.links:
            raise FileExistsError(path)
        self.links.add(path)
        self.link_targets[path] = target

    def read_link(self, path: str) -> str:
        if path not in self.link_targets:
            raise OSError(f"{path} is no symbolic link")
        return self.link_targets[path]

    def real_path(self, path: str) -> str:
        return path

    def names(self, directory: str) -> List[str]:
        if directory not in self.directories:
            raise FileNotFoundError(directory)
        inside = [p for p in [*self.files, *self.directories, *self.link_targets] if p != directory and os.path.dirname(p) == directory]
        return [os.path.basename(p) for p in inside]

    def remove(self, path: str) -> None:
        if path in self.link_targets:
            del self.link_targets[path]
            self.links.discard(path)
            return
        if path not in self.files:
            raise FileNotFoundError(path)
        del self.files[path], self.stamps[path]
        self.links.discard(path)

    def size(self, path: str) -> int:
        return len(self.read(path))

    def mtime(self, path: str) -> float:
        if path not in self.stamps:
            raise FileNotFoundError(path)
        return self.stamps[path]

    def mode(self, path: str) -> int:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.modes.get(path, 0o644)

    def touch(self, path: str) -> None:
        if path not in self.files:
            raise FileNotFoundError(path)
        self.stamps[path] = self.now()

    def refused_rename(self, source: str, target: str) -> Optional[OSError]:
        """What rename(2) raises for this rename, None when it may go ahead."""
        kind, onto = self.kind(source), self.kind(target)
        if kind is None or os.path.dirname(target) not in self.directories:
            return FileNotFoundError(source)
        if onto is not None and onto != kind:  # a file never lands on a directory, nor one on a file
            return IsADirectoryError(target) if onto == "directory" else NotADirectoryError(target)
        filled = onto == "directory" and any(os.path.dirname(p) == target for p in [*self.files, *self.directories])
        return OSError(f"{target} is not empty") if filled else None

    def rename(self, source: str, target: str) -> None:
        refused = self.refused_rename(source, target)
        if refused is not None:
            raise refused
        if self.kind(target) == "file":  # replaced, as rename(2) replaces it
            self.remove(target)
        self.files = {moved(p, source, target): data for p, data in self.files.items()}
        self.stamps = {moved(p, source, target): when for p, when in self.stamps.items()}
        self.modes = {moved(p, source, target): bits for p, bits in self.modes.items()}
        self.links = {moved(p, source, target) for p in self.links}
        self.link_targets = {moved(p, source, target): text for p, text in self.link_targets.items()}
        self.directories = {moved(p, source, target) for p in self.directories}

    def move(self, source: str, target: str) -> None:
        self.rename(source, target)

    def copy_tree(self, source: str, target: str, ignore: Optional[Ignore]) -> None:
        if source not in self.directories:
            raise FileNotFoundError(source)
        self.make_directories(target)
        self.copy_below(source, target, ignore)

    def copy_below(self, source: str, target: str, ignore: Optional[Ignore]) -> None:
        names = self.names(source)
        left_out: Set[str] = set(ignore(source, names)) if ignore else set()
        for name in sorted(n for n in names if n not in left_out):
            origin, copy = os.path.join(source, name), os.path.join(target, name)
            if origin in self.directories:
                self.make_directories(copy)
                self.copy_below(origin, copy, ignore)
            else:
                self.files[copy], self.stamps[copy] = self.files[origin], self.stamps[origin]

    def copy_entry(self, source: str, target: str) -> None:
        if source in self.link_targets:  # as `cp -a`: a link copied as a link
            self.symlink(self.link_targets[source], target)
            return
        self.write(target, self.read(source))
        self.stamps[target] = self.stamps[source]
        if source in self.modes:
            self.modes[target] = self.modes[source]
        if source in self.links:
            self.links.add(target)

    def link(self, source: str, target: str) -> None:
        self.write(target, self.read(source))

    def make_scratch(self, prefix: str) -> str:
        return self.make_scratch_in("/scratch", prefix)

    def make_temporary_file(self, prefix: str, suffix: str, parent: Optional[str]) -> str:
        self.scratches += 1
        place = "/tmp" if parent is None else parent
        if parent is not None and self.kind(parent) != "directory":
            raise FileNotFoundError(parent)
        path = os.path.join(place, f"{prefix}{self.scratches}{suffix}")
        self.make_directories(place)
        self.write(path, b"")
        return path

    def make_scratch_in(self, parent: str, prefix: str) -> str:
        self.scratches += 1
        path = os.path.join(parent, f"{prefix}{self.scratches}")
        self.make_directories(path)
        return path

    def remove_tree(self, path: str) -> None:
        self.files = outside(path, self.files)
        self.stamps = outside(path, self.stamps)
        self.link_targets = outside(path, self.link_targets)
        self.directories = set(outside(path, dict.fromkeys(self.directories)))
        self.links = set(outside(path, dict.fromkeys(self.links)))


def outside(path: str, entries: Dict[str, T]) -> Dict[str, T]:
    """`entries` but `path` and everything below it."""
    return {p: value for p, value in entries.items() if p != path and not p.startswith(path + os.sep)}


def moved(path: str, source: str, target: str) -> str:
    """`path` after `source` is renamed to `target`."""
    return target + path[len(source):] if path == source or path.startswith(source + os.sep) else path
