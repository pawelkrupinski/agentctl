"""FILES, INJECTED (the repository's \"Design rules\" guideline: files are an injected effect since 2026-11-27): a tool
reads and writes files through the `Files` its composition root hands it -- `Files.here()` over the real disk,
`Files.in_memory()` in a unit test -- never `open` / `os.*` itself. `Files` holds every rule (a path taken against its
base and normalised, text as UTF-8, a missing file told apart, a listing sorted, a replacement whole or not at all, a
write's directories made); a `Disk` is only the boundary, bytes at absolute paths: `LocalDisk` (atomic.py for a
replacement) or `InMemoryDisk` (a dict), held alike by tool_files_test.py's contract suite.

  files.read_text(path, errors="strict") -> str   FileNotFoundError when there is none; errors="replace" for a file that may not be UTF-8
  files.read_text_or(path, default) -> str        `default` when there is none
  files.write_text(path, text)                    its directories made
  files.append_text(path, text)                   at the end of the file, made when absent
  files.copy_script(source, target)               a text file copied whole, executable if it starts with `#!`
  files.replace_text(path, text, mode=None)       atomic: a reader sees the old file or the whole new one
  with files.replacing(path) as out: out.write()  the same, written piece by piece; a block that raises leaves `path` be
  files.exists(path) / files.is_file(path) / files.is_dir(path)
  files.list(directory, suffix="") -> [name]      sorted; FileNotFoundError when there is no such directory
  files.under(directory) -> [path]                every file below it, sorted (`os.walk`)
  files.remove(path, missing_ok=True)
  files.read_bytes(path) -> bytes / files.size(path) -> int
  files.write_bytes(path, data)                   its directories made (a binary file: a copy of a .gz, an image)
  files.is_link(path)                             a symbolic link (to a file or a directory); `under` never follows one
  files.symlink(target, path)                     a link to the text `target` (kept as given), its directories made; FileExistsError when taken
  files.read_link(path) -> str                    the text a link holds; OSError when `path` is no link
  files.lexists(path)                             a file, a directory or a link (a dangling one too)
  files.walk_bottom_up(directory)                 (directory, subdirectory names, other names) each real directory below, children first; a link to a directory is among the other names, never followed
  with files.scratch(prefix) as directory:        a new empty directory, removed with all below it after the block
  files.mtime(path) -> float                      seconds since the epoch; FileNotFoundError when there is none
  files.remove_tree(path)                         a directory and all below it; nothing there is fine
  files.make_directories(path)                    the directory and those above it
  files.rename(source, target) -> bool            renamed whole (a directory too; a file replaces a file); False when
                                                  it could not be (onto a filled directory, a kind onto the other: rename(2))
  files.path(*parts) -> str                       the absolute path the parts name, against the base

Real-filesystem INTEGRATION tests stay where the filesystem IS the behaviour (atomic.py's temporaries and their races,
lock files, the CLI black-box harness): this seam is for a tool's own reads and writes."""
from __future__ import annotations

import fnmatch
import io
import os
import shutil
import stat
import tempfile
from types import TracebackType
from typing import BinaryIO, Callable, Iterator, List, Optional, Protocol, Tuple

from ratchets import atomic
from ratchets.seams.in_memory_disk import Ignore, InMemoryDisk


class Disk(Protocol):
    """The boundary: bytes at absolute, normalised paths. A file's directory exists before it is written."""

    def read(self, path: str) -> bytes: ...                                # FileNotFoundError

    def lines(self, path: str, errors: str) -> Iterator[str]: ...          # the text a line at a time, never all held (a log); FileNotFoundError at the first line
    def write(self, path: str, data: bytes) -> None: ...

    def writer(self, path: str) -> BinaryIO: ...                           # the file made empty, kept open for writing until closed (a process's output); its directory exists

    def append(self, path: str, data: bytes) -> None: ...                  # to the end; the file made when absent

    def replace(self, path: str, data: bytes, mode: Optional[int]) -> None: ...  # whole or not at all

    def make_directories(self, path: str) -> None: ...

    def claim_directory(self, path: str) -> bool: ...                      # made by this call alone: False when taken or its parent is missing

    def kind(self, path: str) -> Optional[str]: ...                        # "file", "directory" or None

    def is_link(self, path: str) -> bool: ...                              # a symbolic link; False when there is none

    def is_socket(self, path: str) -> bool: ...                            # a unix socket file; False when there is none

    def symlink(self, target: str, path: str) -> None: ...                 # `path` made a link holding the text `target`; FileExistsError

    def read_link(self, path: str) -> str: ...                             # the text a link holds; OSError when it is none

    def names(self, directory: str) -> List[str]: ...                      # FileNotFoundError; any order

    def real_path(self, path: str) -> str: ...                             # links resolved; the disk's own names, so a path as is

    def remove(self, path: str) -> None: ...                               # FileNotFoundError

    def size(self, path: str) -> int: ...                                  # in bytes, none read; FileNotFoundError

    def mtime(self, path: str) -> float: ...                               # FileNotFoundError

    def mode(self, path: str) -> int: ...                                  # the permission bits (0o755); FileNotFoundError

    def touch(self, path: str) -> None: ...                                # its modification time now; FileNotFoundError

    def rename(self, source: str, target: str) -> None: ...                # OSError; never onto a filled directory

    def move(self, source: str, target: str) -> None: ...                  # as `mv`: a rename, a copy then removal across devices; OSError
    def copy_tree(self, source: str, target: str, ignore: Optional[Ignore]) -> None: ...  # whole, into `target` (merged), mtimes and links kept; `ignore(directory, names)` the names left out

    def copy_entry(self, source: str, target: str) -> None: ...            # one file as `cp -a`: modification time kept, a symbolic link copied as a link; FileNotFoundError

    def link(self, source: str, target: str) -> None: ...                  # `ln -f`: target made to hold source (a hard link, else a copy), FileNotFoundError
    def make_scratch(self, prefix: str) -> str: ...                        # a new empty directory, its absolute path

    def make_temporary_file(self, prefix: str, suffix: str, parent: Optional[str]) -> str: ...  # a new empty file in `parent` (the temporary directory when None), its path; OSError when it cannot be made

    def make_scratch_in(self, parent: str, prefix: str) -> str: ...        # a new empty directory of `parent`'s, its path

    def remove_tree(self, path: str) -> None: ...                          # a directory and all below it; none: fine


class LocalDisk:
    """The real disk."""

    def read(self, path: str) -> bytes:
        with open(path, "rb") as f:
            return f.read()

    def lines(self, path: str, errors: str) -> Iterator[str]:
        with open(path, encoding="utf-8", errors=errors) as f:
            yield from f

    def write(self, path: str, data: bytes) -> None:
        with open(path, "wb") as f:
            f.write(data)

    def writer(self, path: str) -> BinaryIO:
        return open(path, "wb")

    def append(self, path: str, data: bytes) -> None:
        with open(path, "ab") as f:
            f.write(data)

    def replace(self, path: str, data: bytes, mode: Optional[int]) -> None:
        atomic.write_bytes(path, data, mode)

    def make_directories(self, path: str) -> None:
        os.makedirs(path, exist_ok=True)

    def claim_directory(self, path: str) -> bool:
        try:
            os.mkdir(path)
        except OSError:
            return False
        return True

    def kind(self, path: str) -> Optional[str]:
        return "file" if os.path.isfile(path) else "directory" if os.path.isdir(path) else None

    def is_link(self, path: str) -> bool:
        return os.path.islink(path)

    def symlink(self, target: str, path: str) -> None:
        os.symlink(target, path)

    def read_link(self, path: str) -> str:
        return os.readlink(path)

    def is_socket(self, path: str) -> bool:
        try:
            return stat.S_ISSOCK(os.stat(path).st_mode)
        except OSError:
            return False

    def names(self, directory: str) -> List[str]:
        return os.listdir(directory)

    def real_path(self, path: str) -> str:
        return os.path.realpath(path)

    def remove(self, path: str) -> None:
        os.remove(path)

    def size(self, path: str) -> int:
        return os.stat(path).st_size

    def mtime(self, path: str) -> float:
        return os.path.getmtime(path)

    def mode(self, path: str) -> int:
        return stat.S_IMODE(os.stat(path).st_mode)

    def touch(self, path: str) -> None:
        os.utime(path, None)

    def rename(self, source: str, target: str) -> None:
        os.rename(source, target)

    def move(self, source: str, target: str) -> None:
        shutil.move(source, target)

    def copy_tree(self, source: str, target: str, ignore: Optional[Ignore]) -> None:
        shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True, ignore=ignore)

    def copy_entry(self, source: str, target: str) -> None:
        shutil.copy2(source, target, follow_symlinks=False)

    def link(self, source: str, target: str) -> None:
        """A hard link (no second copy of a large archive); a copy where the two are on different devices."""
        if os.path.lexists(target):
            os.remove(target)
        try:
            os.link(source, target)
        except OSError:  # across devices, or a filesystem that allows no hard link (EXDEV, EPERM, ENOTSUP)
            shutil.copyfile(source, target)

    def make_scratch(self, prefix: str) -> str:
        return os.path.realpath(tempfile.mkdtemp(prefix=prefix))

    def make_temporary_file(self, prefix: str, suffix: str, parent: Optional[str]) -> str:
        handle, path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=parent)
        os.close(handle)
        return path

    def make_scratch_in(self, parent: str, prefix: str) -> str:
        return tempfile.mkdtemp(prefix=prefix, dir=parent)

    def remove_tree(self, path: str) -> None:
        shutil.rmtree(path, ignore_errors=True)


class Replacing:
    """`path`'s new text, gathered and handed to the disk whole when the block ends well; nothing when it raises."""

    def __init__(self, files: "Files", path: str, mode: Optional[int]) -> None:
        self.files, self.path, self.mode = files, path, mode
        self.out = io.StringIO()

    def __enter__(self) -> io.StringIO:
        return self.out

    def __exit__(self, kind: Optional[type], _value: Optional[BaseException], _trace: Optional[TracebackType]) -> None:
        if kind is None:
            self.files.replace_text(self.path, self.out.getvalue(), self.mode)


class Scratch:
    """A new directory for the length of a block (a proof's output, a mutant's copy)."""

    def __init__(self, disk: Disk, prefix: str) -> None:
        self.disk, self.prefix, self.path = disk, prefix, ""

    def __enter__(self) -> str:
        self.path = self.disk.make_scratch(self.prefix)
        return self.path

    def __exit__(self, kind: Optional[type], _value: Optional[BaseException], _trace: Optional[TracebackType]) -> None:
        self.disk.remove_tree(self.path)


class Files:
    """Every rule of a tool's file reads and writes, over a `Disk`; paths taken against `base`."""

    def __init__(self, disk: Disk, base: str) -> None:
        self.disk = disk
        self.base = os.path.normpath(os.path.join(os.sep, base))

    @classmethod
    def here(cls) -> "Files":
        return cls(LocalDisk(), os.getcwd())

    @classmethod
    def in_memory(cls, base: str = "/work", now: Callable[[], float] = lambda: 0.0) -> "Files":
        return cls(InMemoryDisk(now), base)

    def path(self, *parts: str) -> str:
        return os.path.normpath(os.path.join(self.base, *parts))

    def read_text(self, path: str, errors: str = "strict") -> str:
        return self.disk.read(self.path(path)).decode("utf-8", errors=errors)

    def lines(self, path: str, errors: str = "strict") -> Iterator[str]:
        """The file's lines, newlines kept, read as they are asked for: a log too large to hold."""
        return self.disk.lines(self.path(path), errors)

    def read_bytes(self, path: str) -> bytes:
        return self.disk.read(self.path(path))

    def write_bytes(self, path: str, data: bytes) -> None:
        full = self.path(path)
        self.disk.make_directories(os.path.dirname(full))
        self.disk.write(full, data)

    def copy_file(self, source: str, target: str) -> None:
        """`source`'s bytes whole into `target` (its directories made): a report kept beside the others."""
        self.write_bytes(target, self.read_bytes(source))

    def is_link(self, path: str) -> bool:
        return self.disk.is_link(self.path(path))

    def is_socket(self, path: str) -> bool:
        """A unix socket file stands at `path` (a kept JVM's listening address)."""
        return self.disk.is_socket(self.path(path))

    def symlink(self, target: str, path: str) -> None:
        """`path` made a symbolic link holding the text `target` as given (its directories made); FileExistsError when
        something is there, a dangling link too."""
        full = self.path(path)
        self.disk.make_directories(os.path.dirname(full))
        self.disk.symlink(target, full)

    def read_link(self, path: str) -> str:
        """The text a link holds; OSError when `path` is no link."""
        return self.disk.read_link(self.path(path))

    def lexists(self, path: str) -> bool:
        """Something stands at `path`, a link whose target is gone too."""
        full = self.path(path)
        return self.disk.kind(full) is not None or self.disk.is_link(full)

    def copy_entry(self, source: str, target: str) -> None:
        """One file or link copied beside what is there, as `cp -a` does, so a staged tree is merged entry by entry."""
        self.disk.copy_entry(self.path(source), self.path(target))

    def move(self, source: str, target: str) -> None:
        """`mv source target`: renamed, or copied and removed where the two are on different devices."""
        self.disk.move(self.path(source), self.path(target))

    def link_file(self, source: str, target: str) -> None:
        """`ln -f source target`: `target` replaced by a hard link to `source` (a copy across devices), so a large
        archive uploaded under two names is not held twice."""
        self.disk.link(self.path(source), self.path(target))

    def size(self, path: str) -> int:
        """A file's size in bytes; FileNotFoundError when there is none."""
        return self.disk.size(self.path(path))

    def new_directory(self, parent: str, prefix: str) -> str:
        """A new empty directory of `parent`'s (made when absent) under a name no other has: its path."""
        full = self.path(parent)
        self.disk.make_directories(full)
        return self.disk.make_scratch_in(full, prefix)

    def temporary_file(self, prefix: str, suffix: str, text: str = "", parent: Optional[str] = None) -> str:
        """A new file under a name no other has, in `parent` (the temporary directory when None), holding `text`: its
        path; OSError when it cannot be made."""
        path = self.disk.make_temporary_file(prefix, suffix, None if parent is None else self.path(parent))
        self.disk.write(path, text.encode("utf-8"))
        return path

    def make_scratch(self, prefix: str) -> str:
        """A new empty directory in the temporary directory, its real path; the caller removes it (`remove_tree`)."""
        return self.disk.make_scratch(prefix)

    def scratch(self, prefix: str = "scratch-") -> "Scratch":
        """`with files.scratch() as directory:` a new empty directory, removed with all below it when the block ends."""
        return Scratch(self.disk, prefix)

    def read_text_or(self, path: str, default: str, errors: str = "strict") -> str:
        try:
            return self.read_text(path, errors)
        except FileNotFoundError:
            return default

    def write_text(self, path: str, text: str) -> None:
        full = self.path(path)
        self.disk.make_directories(os.path.dirname(full))
        self.disk.write(full, text.encode("utf-8"))

    def writer(self, path: str) -> BinaryIO:
        """The file made empty (its directories made) and held open for writing: where a process's output goes, closed by
        the caller. In memory the bytes land when it is closed."""
        full = self.path(path)
        self.disk.make_directories(os.path.dirname(full))
        return self.disk.writer(full)

    def append_text(self, path: str, text: str) -> None:
        """`text` at the end of the file (made, with its directories, when there is none): a log line, a step output."""
        full = self.path(path)
        self.disk.make_directories(os.path.dirname(full))
        self.disk.append(full, text.encode("utf-8"))

    def replace_bytes(self, path: str, data: bytes, mode: Optional[int] = None) -> None:
        """`data` as the whole file or not at all (its directories made): a cache entry no reader sees half written."""
        full = self.path(path)
        self.disk.make_directories(os.path.dirname(full))
        self.disk.replace(full, data, mode)

    def replace_text(self, path: str, text: str, mode: Optional[int] = None) -> None:
        self.replace_bytes(path, text.encode("utf-8"), mode)

    def copy_script(self, source: str, target: str) -> None:
        """`source`'s text whole into `target` (its directories made): executable when it starts with a shebang."""
        text = self.read_text(source)
        self.replace_text(target, text, 0o755 if text.startswith("#!") else 0o644)

    def replacing(self, path: str, mode: Optional[int] = None) -> Replacing:
        return Replacing(self, path, mode)

    def exists(self, path: str) -> bool:
        return self.disk.kind(self.path(path)) is not None

    def is_file(self, path: str) -> bool:
        return self.disk.kind(self.path(path)) == "file"

    def is_dir(self, path: str) -> bool:
        return self.disk.kind(self.path(path)) == "directory"

    def physical(self, path: str) -> str:
        """The directory's real path (links resolved); "" when `path` is no directory (gone, or never one)."""
        return self.disk.real_path(self.path(path)) if self.is_dir(path) else ""

    def list(self, directory: str, suffix: str = "") -> List[str]:
        return sorted(n for n in self.disk.names(self.path(directory)) if n.endswith(suffix))

    def under(self, directory: str) -> List[str]:
        return sorted(self.walk(self.path(directory)))

    def walk(self, directory: str) -> Iterator[str]:
        for name in self.disk.names(directory):
            full = os.path.join(directory, name)
            if self.disk.kind(full) == "directory":
                if not self.disk.is_link(full):  # as os.walk: a link to a directory is never followed
                    yield from self.walk(full)
            else:
                yield full

    def walk_bottom_up(self, directory: str) -> Iterator[Tuple[str, List[str], List[str]]]:
        """Every real directory at and below `directory`, children before their parent, as `os.walk(topdown=False)`
        lists them, but a link to a directory is among the OTHER names (an entry to prune, never followed): its path,
        its subdirectory names and the names of every other entry, each sorted. A parent's names are read before its
        children are visited, so a caller removing entries as it goes reads the state it left with `list`."""
        yield from self.up(self.path(directory))

    def up(self, directory: str) -> Iterator[Tuple[str, List[str], List[str]]]:
        names = sorted(self.disk.names(directory))
        subdirectories = [n for n in names if self.disk.kind(os.path.join(directory, n)) == "directory" and not self.disk.is_link(os.path.join(directory, n))]
        for name in subdirectories:
            yield from self.up(os.path.join(directory, name))
        yield directory, subdirectories, [n for n in names if n not in subdirectories]

    def matching(self, directory: str, pattern: str) -> List[str]:
        """The paths below `directory` (taken literally) that the glob `pattern` of `/`-separated segments names, sorted,
        as glob.glob does: `*` never takes a dot-name, a segment without a wildcard names itself, none matching is none."""
        found = [self.path(directory)]
        for segment in pattern.split("/"):
            found = [m for base in found for m in self.matches_in(base, segment)]
        return sorted(found)

    def matches_in(self, base: str, segment: str) -> List[str]:
        if not any(c in segment for c in "*?["):
            full = os.path.join(base, segment)
            return [full] if self.disk.kind(full) is not None else []
        try:
            names = self.disk.names(base)
        except OSError:
            return []
        return [os.path.join(base, n) for n in names if fnmatch.fnmatchcase(n, segment) and (segment.startswith(".") or not n.startswith("."))]

    def remove(self, path: str, missing_ok: bool = True) -> None:
        try:
            self.disk.remove(self.path(path))
        except FileNotFoundError:
            if not missing_ok:
                raise

    def mtime(self, path: str) -> float:
        return self.disk.mtime(self.path(path))

    def mode(self, path: str) -> int:
        """A file's permission bits, as `replace_text(..., mode=)` sets them; FileNotFoundError when there is none."""
        return self.disk.mode(self.path(path))

    def touch(self, path: str) -> None:
        """The file's modification time made now; FileNotFoundError when there is none."""
        self.disk.touch(self.path(path))

    def remove_tree(self, path: str) -> None:
        """A directory and all below it; nothing there is fine."""
        self.disk.remove_tree(self.path(path))

    def make_directories(self, path: str) -> None:
        self.disk.make_directories(self.path(path))

    def copy_tree(self, source: str, target: str, ignore: Optional[Ignore] = None) -> None:
        """A directory and all below it copied into `target` (made, empty directories too, merged into what is there),
        as shutil.copytree does: modification times and symbolic links kept. `ignore(directory, names)` names the entries
        of a source directory (its absolute path) left out, as copytree's `ignore` does."""
        self.disk.copy_tree(self.path(source), self.path(target), ignore)

    def claim_directory(self, path: str) -> bool:
        """Make `path` (one level: its parent exists) and say whether this call made it: a lock other runs race for."""
        return self.disk.claim_directory(self.path(path))

    def rename(self, source: str, target: str) -> bool:
        try:
            self.disk.rename(self.path(source), self.path(target))
        except OSError:
            return False
        return True
