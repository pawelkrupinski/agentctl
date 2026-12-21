"""THE MEASURE CACHE: a measure of one file is a function of the file's text and of this library's code, so a second
process that reads the same text under the same library reads the answer instead of measuring it again.

Off unless `$RATCHETS_MEASURE_CACHE` names a directory (the default is the old behaviour: measure every time). The parity
harness (`parity verdicts`) turns it on for its judges: every judge call is a process of its own that measures the whole
tree (~410 calls over ~200 ranges, all of one checkout), so the same 661 Python modules and 4800 JVM sources were measured
once per call (measured 2026-12-21: 76 min of ~33 s calls on a 32-core runner, parallelism not the bound).

An entry is a pickle at `<directory>/<sha256 of library, namespace and key parts>`, written whole or not at all (a reader
sees nothing or all of it; two writers of one key write the same bytes). The library digest is every `.py` of this package:
any change to the library changes every key, so a `before` and an `after` side never share an answer they did not both
compute. An entry that cannot be read back (a half-copied directory, another Python's pickle) is measured again.
The directory holds only what this process's own runs wrote: it is never a place to read untrusted pickles from."""
from __future__ import annotations

import hashlib
import os
import pickle
from typing import Any, Callable, Mapping, Optional, Sequence, Tuple, TypeVar

from ratchets import tool_process
from ratchets.seams.tool_files import Files

ENVIRONMENT = "RATCHETS_MEASURE_CACHE"
T = TypeVar("T")


def library_digest(files: Files, package: str) -> str:
    """The sha256 over every `.py` below `package` (path and bytes, in path order): what the measures are made of."""
    digest = hashlib.sha256()
    for path in files.under(package):
        if path.endswith(".py") and "__pycache__" not in path:
            digest.update(os.path.relpath(path, package).encode("utf-8") + b"\0" + files.read_bytes(path) + b"\0")
    return digest.hexdigest()


def text_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


class MeasureCache:
    """The answers measured under `directory` (none: nothing is kept, every call measures). `files` is the disk it keeps them on."""

    def __init__(self, files: Files, directory: Optional[str], package: Optional[str] = None) -> None:
        self.files, self.directory = files, directory or None
        self.package = package or os.path.dirname(os.path.abspath(__file__))
        self.library: Optional[str] = None

    @classmethod
    def of(cls, env: Mapping[str, str], files: Files) -> "MeasureCache":
        """The cache `$RATCHETS_MEASURE_CACHE` names in `env` (the caller's, read once at its entry); an empty one when unset."""
        return cls(files, env.get(ENVIRONMENT))

    @classmethod
    def here(cls) -> "MeasureCache":
        return cls.of(tool_process.environment(), Files.here())

    def recall(self, namespace: str, key: Sequence[str], measure: Callable[[], T]) -> T:
        """The answer kept under (`namespace`, `key`), else `measure()` kept and returned. `measure` must be a function of the
        key parts alone (and of the library): put everything it reads in them."""
        if self.directory is None:
            return measure()
        path = os.path.join(self.directory, self.name(namespace, key))
        kept = self.read(path)
        if kept is not None:
            return kept[0]
        value = measure()
        self.files.replace_bytes(path, pickle.dumps((value,), protocol=pickle.HIGHEST_PROTOCOL))
        return value

    def read(self, path: str) -> Optional[Tuple[Any, ...]]:
        """The one-tuple an entry holds, None when there is none or it cannot be read back."""
        try:
            data = self.files.read_bytes(path)
            kept = pickle.loads(data)
        except (OSError, EOFError, pickle.UnpicklingError, AttributeError, ImportError, IndexError, ValueError):
            return None
        return kept if isinstance(kept, tuple) and len(kept) == 1 else None

    def name(self, namespace: str, key: Sequence[str]) -> str:
        if self.library is None:
            self.library = library_digest(self.files, self.package)
        digest = hashlib.sha256()
        for part in (self.library, namespace, *key):
            digest.update(str(len(part)).encode("ascii") + b":" + part.encode("utf-8", errors="surrogatepass"))
        return digest.hexdigest()
