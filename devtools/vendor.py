#!/usr/bin/env python3
"""devtools/vendor.py: the files agentctl keeps as BYTE-EQUAL copies of the movies repository's (the owner, 2026-11-26:
one type checker for both, and agentctl never depends on movies -- so what both run is copied, not imported). Since
2026-12-20 that is the pinned pyright's package.json and lock alone: the design rules and ratchet engine are the shared
ratchets library's (vendor/ratchets, devtools/ratchetslib.py).

  python3 devtools/vendor.py sync    copy every file from the movies checkout (MOVIES_ROOT, default ~/projects/movies)
                                     over its copy here and record the digests in quality/pyright/VENDORED.tsv
  python3 devtools/vendor.py check   every copy still has its recorded digest (a local edit fails); and, where the movies
                                     checkout exists, every copy still equals movies' file (drift fails, naming the file)

VENDORED.tsv: `<copy, relative to the checkout><TAB><movies path><TAB><sha256>`. A change to a copy is made in movies
first (a movies lane), then `sync` here; an agentctl-side improvement is written down for movies, never edited in place.
  python3 devtools/vendor.py drift   only the drift: exit 1 while the movies checkout is ahead of a copy (what the
                                     VENDOR_DRIFT condition's probe asks)
  python3 devtools/vendor.py edited  exit 1 while a copy differs from its recorded digest (drifted on both sides: the
                                     automatic sync stops before overwriting it and leaves it to the agent)
  python3 devtools/vendor.py signature   one digest of the movies files the copies follow: a new one is a new movies
                                     state to sync (a failed automatic sync is retried for it, lib/agentctl/vendordrift.py)
Without the movies checkout `check` reads the digests only: agentctl's CI stays standalone.
"""
import hashlib
import os
import pwd
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # ratchets_path, under `python3 -I` too
import ratchets_path  # noqa: E402,F401  (the library's git leaf)
from ratchets import tool_git  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TABLE = os.path.join("quality", "pyright", "VENDORED.tsv")
DEFAULT_MOVIES = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "projects", "movies")  # the account's, not a test's $HOME


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_table(root=ROOT):
    with open(os.path.join(root, TABLE)) as f:
        return table_rows(f.read())


def table_rows(text):
    """The table's (copy, movies path, digest) rows: every line but a blank one or a `#` comment."""
    rows = []
    for line in text.splitlines(keepends=True):
        if line.strip() and not line.startswith("#"):
            copy, source, recorded = line.rstrip("\n").split("\t")
            rows.append((copy, source, recorded))
    return rows


def movies_root():
    root = os.environ.get("MOVIES_ROOT") or DEFAULT_MOVIES
    return root if os.path.isdir(root) else ""


DRIFTED = "drifted from movies"
EDITED = "edited here"


def drifted(root=ROOT, movies=None):
    """The copies whose movies file moved ahead (the movies checkout changed a vendored file): `sync` repairs them."""
    return containing(problems(root, movies), DRIFTED)


def touched(root=ROOT, base="origin/main"):
    """The vendored copies (and the table) this checkout's commits change against `base`'s merge base, or None when
    git cannot say (no such base): the push's own change to what it vendors."""
    git = tool_git.Git.here(root)
    fork = git.line("merge-base", base, "HEAD")
    if not fork:
        return None
    changed = set(git.lines("diff", "--name-only", fork, "HEAD"))
    return sorted(changed & set(synced_paths(root)))


def synced_paths(root=ROOT):
    """Every file a sync writes: the copies and their table."""
    return [copy for copy, _s, _d in read_table(root)] + [TABLE]


def drift_verdict(root=ROOT, movies=None, base="origin/main"):
    """(blocking, reported) drift. THE STRUCTURAL FIX (2026-11-27: three movies changes to a vendored file each refused
    every agentctl push): drift blocks only a push that touches a copy or the table itself (or one git cannot place
    against `base`); otherwise it is reported, and the VENDOR_DRIFT condition (lib/agentctl/vendordrift.py) has an
    agent sync it."""
    found = drifted(root, movies)
    return (found, []) if found and touched(root, base) != [] else ([], found)


def edited(root=ROOT, movies=None):
    """The copies changed here since their recorded digest: a `sync` would copy over the edit and lose it."""
    return containing(problems(root, movies), EDITED)


def containing(lines, marker):
    """The lines naming `marker`."""
    return [x for x in lines if marker in x]


def problems(root=ROOT, movies=None):
    """Why the copies are not as recorded: an edited copy, a missing one, and (with a movies checkout) a drifted one."""
    movies = movies_root() if movies is None else movies
    out = []
    for copy, source, recorded in read_table(root):
        path = os.path.join(root, copy)
        out += copy_problems(copy, source, recorded, digest(path) if os.path.isfile(path) else None, movies_digest(movies, source))
    return out


def copy_problems(copy, source, recorded, own, theirs):
    """Why one copy is not as recorded: missing (`own`, its digest, is None), edited (`own` is not `recorded`), or drifted
    (`theirs`, the movies file's digest, is neither `-`, no such file, nor `own`)."""
    if own is None:
        return [f"{copy}: missing"]
    out = []
    if own != recorded:
        out.append(f"{copy}: {EDITED} (digest differs from VENDORED.tsv): change it in movies, then `vendor.py sync`")
    if theirs not in ("-", own):
        out.append(f"{copy}: {DRIFTED}' {source}: `python3 devtools/vendor.py sync`, or write down the "
                   "change for a movies lane")
    return out


def write_text(path, text):
    with open(path, "w") as f:
        f.write(text)


def signature(root=ROOT, movies=None):
    """One digest over the movies files the copies follow (`-` for one missing): it changes whenever movies moves a
    vendored file again, so a sync that failed for one state of movies is tried again for the next."""
    movies = movies_root() if movies is None else movies
    sources = [source for _copy, source, _recorded in read_table(root)]
    parts = [f"{source}\t{movies_digest(movies, source)}\n" for source in sources]
    return hashlib.sha256("".join(parts).encode()).hexdigest()


def movies_digest(movies, source):
    """The digest of the movies checkout's file `source`, `-` with no checkout or no such file."""
    theirs = movies_path(movies, source)
    return digest(theirs) if os.path.isfile(theirs) else "-"


def movies_path(movies, source):
    """`source` in the movies checkout, "" (no file) without one."""
    return os.path.join(movies, source) if movies else ""


def sync(root=ROOT, movies=None):
    movies = movies or movies_root()
    if not movies:
        print("vendor: no movies checkout (MOVIES_ROOT or ~/projects/movies)", file=sys.stderr)
        return 2
    rows = copy_files(root, movies)
    write_text(os.path.join(root, TABLE), table_header(root) + "".join("\t".join(r) + "\n" for r in rows))
    print(f"vendor: {len(rows)} copies synced from {movies}")
    return 0


def copy_files(root, movies):
    """Copy every vendored file from movies over its copy; the table's new rows."""
    rows = []
    for copy, source, _ in read_table(root):
        os.makedirs(os.path.dirname(os.path.join(root, copy)), exist_ok=True)  # a copy may start a directory of its own
        shutil.copyfile(os.path.join(movies, source), os.path.join(root, copy))
        rows.append((copy, source, digest(os.path.join(root, copy))))
    return rows


def table_header(root):
    return comment_lines(read_text_or(os.path.join(root, TABLE), ""))


def comment_lines(text):
    """The `#` comment lines of the table's text (its header), newlines kept."""
    return "".join(line for line in text.splitlines(keepends=True) if line.startswith("#"))


def read_text_or(path, default):
    """The text at path, or default when it cannot be read (agentctl.statefile's own rule: vendor.py stands alone)."""
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default


def report(found, none_found):
    """Print the findings (or `none_found`); the exit code is 1 when there are any."""
    print("\n".join(found) or none_found)
    return 1 if found else 0


def print_signature():
    print(signature())
    return 0


COMMANDS = {
    "sync": sync,
    "check": lambda: report(problems(), "vendor: every copy as recorded"),
    "drift": lambda: report(drifted(), "vendor: no copy drifted from movies"),
    "edited": lambda: report(edited(), "vendor: no copy edited here"),
    "signature": print_signature,
}


def main(argv):
    command = COMMANDS.get(argv[0]) if argv else None
    if command is None:
        print(__doc__)
        return 2
    return command()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
