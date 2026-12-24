# agentctl, part `textfiles`: THE LEAF text is appended to, parent directories are made and paths are globbed through
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files): the callers decide, this module touches the disk.

import glob
import os


def append_text(path: str, text: str) -> None:
    """`text` added to the end of the file at path (made when missing)."""
    with open(path, "a") as f:
        f.write(text)


def read_text(path: str) -> str:
    """The text of the file at path; OSError when it cannot be read."""
    with open(path) as f:
        return f.read()


def mtime_of(path: str) -> float:
    """The modification time of the file at path; OSError when it cannot be stat'ed."""
    return os.path.getmtime(path)


def is_file(path: str) -> bool:
    """Whether path names an existing regular file."""
    return os.path.isfile(path)


def remove_file(path: str) -> None:
    """The file at path removed; OSError when there is none or it cannot be."""
    os.unlink(path)


def change_directory(path: str) -> None:
    """The process's working directory set to path; OSError when it cannot be."""
    os.chdir(path)


def ensure_parent(path: str) -> None:
    """The directory path lies in, made with its parents when missing."""
    os.makedirs(os.path.dirname(path), exist_ok=True)


def glob_paths(pattern: str) -> list[str]:
    """The paths matching the glob pattern, in the order the disk lists them."""
    return glob.glob(pattern)
