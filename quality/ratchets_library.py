"""THE SHARED RATCHETS LIBRARY (vendor/ratchets: pawelkrupinski/ratchets at a release tag, copied in whole by
devtools/ratchetslib.py and held byte-equal to it): the one place a tool of quality/ puts the library's Python package
on its path, and builds the environment a library gate runs under.

    import ratchets_library
    ratchets_library.enable()
    from ratchets import baseline_ratchet

A checkout whose vendor/ratchets is gone has no package: that is exit 2 (could not measure), saying how to restore it,
never an ImportError traceback and never a pass. Spec: tests/test_ratchets_library.py."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join("vendor", "ratchets", "python")
FIX = "python3 devtools/ratchetslib.py sync <tag>"


def package_directory(root=ROOT):
    return os.path.join(root, PACKAGE)


def enable(root=ROOT):
    """Puts the library's package on sys.path; exits 2, saying how to restore it, when it is not there."""
    directory = package_directory(root)
    if not os.path.isdir(os.path.join(directory, "ratchets")):
        print(f"{PACKAGE}/ratchets is missing, so the shared ratchets cannot run: `{FIX}`", file=sys.stderr)
        raise SystemExit(2)
    if directory not in sys.path:
        sys.path.insert(0, directory)


# The variables git sets for a hook: they pin every git command to the PUSHING repository, so a gate run in another
# checkout (the hook's detached tree, the selftest's scratch repository) would read and write the wrong index.
REPOSITORY_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")


def environment(root=ROOT, base=None):
    """`base` (default: this process's environment) with the library's package first on PYTHONPATH, and no git
    variable naming a repository (the checkout a gate runs in is the one it judges)."""
    env = {k: v for k, v in (os.environ if base is None else base).items() if k not in REPOSITORY_VARIABLES}
    env["PYTHONPATH"] = os.pathsep.join(p for p in (package_directory(root), env.get("PYTHONPATH", "")) if p)
    return env
