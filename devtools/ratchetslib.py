#!/usr/bin/env python3
"""devtools/ratchetslib.py: the shared ratchets library (github.com/pawelkrupinski/ratchets), vendored at a release tag.

  python3 devtools/ratchetslib.py sync TAG [--library DIR]   replace vendor/ratchets with TAG's python/ratchets, node/pyright, defaults/ and
                                                             LICENSE (`git archive` of a checkout of the library: DIR, default
                                                             $RATCHETS_LIBRARY or ~/projects/ratchets) and record the tag, its
                                                             commit and every file's sha256 in vendor/ratchets/VENDORED.tsv
  python3 devtools/ratchetslib.py check [--library DIR]      every file still has its recorded digest and nothing else is there
                                                             (an edit, an added or a missing file fails); with a library
                                                             checkout, the recorded tag still names the recorded commit and a
                                                             newer `vX.Y.Z` tag is SAID (never a failure: a bump is a choice)

WHY VENDORED, NOT A SUBMODULE (measured 2026-12-20): ci-runner runs agentctl from `git archive <rev> | tar -x` of its mirror
(infra nix/hosts/ci-runner/agentctl.nix), and `git archive` does not carry a submodule's files; the checkout `~/bin` and every
worktree `git worktree add` makes would each need `git submodule update --init` too. A vendored tree is in every checkout
and archive, and this check holds it byte-equal to the release it names. Never edit a file there: fix it in the library, tag,
then `sync` the tag (the parity harness, `bin/parity` in the library, is how a bump is judged: CLAUDE.md, "The ratchets").

vendor/ratchets/VENDORED.tsv: `tag<TAB>vX.Y.Z` and `commit<TAB><40 hex>` rows, then `<path><TAB><sha256>` for every file."""
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VENDOR = os.path.join("vendor", "ratchets")
TABLE = os.path.join(VENDOR, "VENDORED.tsv")
PATHS = ("python/ratchets", "node/pyright", "defaults", "LICENSE")
TAG = re.compile(r"^v\d+\.\d+\.\d+$")
IGNORED = ("__pycache__",)


def default_library():
    return os.environ.get("RATCHETS_LIBRARY") or os.path.expanduser("~/projects/ratchets")


def digest_of(data):
    return hashlib.sha256(data).hexdigest()


def files_under(root):
    """Every file below root's VENDOR directory but its table, by path from VENDOR, sorted."""
    base = os.path.join(root, VENDOR)
    found = []
    for directory, dirs, names in os.walk(base):
        dirs[:] = [d for d in dirs if d not in IGNORED]
        found += [os.path.relpath(os.path.join(directory, n), base) for n in names]
    return sorted(p for p in found if p != "VENDORED.tsv")


def table_lines(root):
    """The recorded table's rows as cells; ValueError when it cannot be read."""
    try:
        with open(os.path.join(root, TABLE)) as f:
            return [line.rstrip("\n").split("\t") for line in f if line.strip() and not line.startswith("#")]
    except OSError as e:
        raise ValueError(f"{TABLE} cannot be read: {e}") from e


def read_table(root):
    """({'tag': .., 'commit': ..}, {path: sha256}) of the recorded table; ValueError when it is missing or malformed."""
    meta, digests = {}, {}
    for cells in table_lines(root):
        if len(cells) != 2:
            raise ValueError(f"{TABLE}: not `<key><TAB><value>`: {cells!r}")
        (meta if cells[0] in ("tag", "commit") else digests)[cells[0]] = cells[1]
    if not TAG.match(meta.get("tag", "")) or not re.match(r"^[0-9a-f]{40}$", meta.get("commit", "")) or not digests:
        raise ValueError(f"{TABLE}: needs a `tag vX.Y.Z` row, a `commit <40 hex>` row and the file digests")
    return meta, digests


def problems(root):
    """Why vendor/ratchets is not as recorded: an edited, missing or unrecorded file (one sentence each)."""
    meta, recorded = read_table(root)
    present = files_under(root)
    out = [f"{VENDOR}/{p}: not in {TABLE} (an added file)" for p in present if p not in recorded]
    for path, want in sorted(recorded.items()):
        full = os.path.join(root, VENDOR, path)
        if not os.path.isfile(full):
            out.append(f"{VENDOR}/{path}: missing")
        elif digest_of(open(full, "rb").read()) != want:
            out.append(f"{VENDOR}/{path}: edited here (digest differs from {TABLE}): fix it in the library, tag, then `sync` the tag")
    return out


def run_git(library, *args):
    done = subprocess.run(["git", "-C", library, *args], capture_output=True)
    if done.returncode:
        raise ValueError(f"git -C {library} {' '.join(args)}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def tag_commit(library, tag):
    """The commit a release tag names (an annotated tag peeled)."""
    return run_git(library, "rev-parse", f"{tag}^{{commit}}").decode().strip()


def archive_files(library, tag):
    """{path from VENDOR: bytes} of the library's python/ratchets, defaults/ and LICENSE at `tag`, laid out as the library has them."""
    data = run_git(library, "archive", "--format=tar", tag, *PATHS)
    out = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in tar.getmembers():
            if member.isfile():
                out[member.name] = tar.extractfile(member).read()
    return out


def sync(root, library, tag):
    if not TAG.match(tag):
        raise ValueError(f"{tag!r} is no release tag (vX.Y.Z)")
    commit = tag_commit(library, tag)
    files = archive_files(library, tag)
    if not any(p.startswith("python/ratchets/") for p in files):
        raise ValueError(f"{tag} of {library} holds no python/ratchets: nothing to vendor")
    shutil.rmtree(os.path.join(root, VENDOR), ignore_errors=True)
    for path, data in files.items():
        full = os.path.join(root, VENDOR, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)
    rows = [f"tag\t{tag}", f"commit\t{commit}"] + [f"{p}\t{digest_of(files[p])}" for p in sorted(files)]
    with open(os.path.join(root, TABLE), "w") as f:
        f.write("# THE SHARED RATCHETS LIBRARY at a release tag, byte for byte (devtools/ratchetslib.py sync TAG): tag, commit, then every file's sha256.\n"
                + "\n".join(rows) + "\n")
    return len(files)


def newer_tags(library, tag):
    """The library's `vX.Y.Z` tags after `tag` (by version), for the note `check` prints."""
    def version(name):
        return tuple(int(x) for x in name[1:].split("."))
    names = [t for t in run_git(library, "tag", "--list", "v*").decode().split() if TAG.match(t)]
    return sorted((t for t in names if version(t) > version(tag)), key=version)


def library_problems(root, library):
    """(problems, notes) against a library checkout: the recorded tag must still name the recorded commit."""
    meta, _ = read_table(root)
    actual = tag_commit(library, meta["tag"])
    bad = [] if actual == meta["commit"] else [f"{meta['tag']} names {actual[:8]} in {library}, {TABLE} records {meta['commit'][:8]}"]
    newer = newer_tags(library, meta["tag"])
    return bad, ([f"a newer release exists: {', '.join(newer)} (`sync`, then the library's bin/parity)"] if newer else [])


def option(argv, name, default):
    return argv[argv.index(name) + 1] if name in argv else default


def main(argv):
    root = ROOT
    library = option(argv, "--library", default_library())
    try:
        if argv[:1] == ["sync"] and len(argv) >= 2:
            print(f"ratchetslib: {sync(root, library, argv[1])} files vendored from {library} at {argv[1]}")
            return 0
        if argv[:1] == ["check"]:
            found, notes = problems(root), []
            if os.path.isdir(os.path.join(library, ".git")) or os.path.isfile(os.path.join(library, ".git")):
                extra, notes = library_problems(root, library)
                found += extra
            print("\n".join(found + notes) or "ratchetslib: vendor/ratchets as recorded")
            return 1 if found else 0
    except ValueError as e:
        print(f"ratchetslib: {e}", file=sys.stderr)
        return 2
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
