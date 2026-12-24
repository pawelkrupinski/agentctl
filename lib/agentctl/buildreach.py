# agentctl, part `buildreach`: what the sbt build reaches and what a build file's change moves in a rechecked change: out of the build's reach, the build files' reasons for a full recheck
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.core import git
from agentctl.buildview import BUILD_VIEW_PATHS, build_view_change, read_build
from agentctl.queue import named_reader, selection_at, selection_change
from agentctl.queue import SELECTION_PATHS


# OUT OF THE BUILD'S REACH (the owner, 2026-11-21: "narrow the 27 'build' rechecks (about 24 min each)"; 26 of them in
# 11-19..21 were BUILD-AWARE's view moving, every view holding e2e, worker and repochecks -- the `basic` lines every sbt
# check runs -- 12 of those 26 changes to scripts, docs, workflows, infra or the mobile apps, 5 of them touching no file
# the build compiles, reads or names). A change none of whose paths the build reaches -- none under an sbt project's directory, the build
# itself (a root *.sbt, project/), the shared resources (test/, data/, conf/), and none the build's own files name --
# (a root Markdown file -- CLAUDE.md -- is no input of the build) runs under the new build only the checks that read its files, which are the lint and script self-tests its paths
# select; the verify round runs exactly those, over the combined tree, under the new build (with every test config
# compiled). Every other check -- the basic lines, the area tests -- reads none of its files, and main's own landing
# check ran them under the new build: the verify round, not the full one. A file the change has that names the build
# file still forces the full round (named_reader, queue.py).
BUILD_SHARED_DIRS = ("test", "data", "conf")


def _in_build(p: str, dirs: set[str]) -> bool:
    """Whether path p is the build's, or compiled by it: a root file but Markdown, a project directory's, a source."""
    return bool(("/" not in p and not p.endswith(".md")) or p.split("/", 1)[0] in dirs or p.split("/")[1:2] == ["src"]
                or p.endswith((".scala", ".java")))


def _build_files(tree: str, tip: str) -> list[str]:
    """The files at tip the sbt build reads: project/ (but target directories) and the root .sbt files."""
    return build_file_names(git(tree, "ls-tree", "-r", "--name-only", tip, "--", "project", check=False).stdout,
                            git(tree, "ls-tree", "--name-only", tip, check=False).stdout)


def build_file_names(project_listing: str, root_listing: str) -> list[str]:
    """The sbt build's files of two `git ls-tree --name-only` listings: project/'s (no target directory's) and the root's .sbt."""
    return [f for f in project_listing.split() if "/target/" not in f"/{f}"] + [f for f in root_listing.split() if f.endswith(".sbt")]


def out_of_build_reach(tree: str, tip: str, paths: list[str]):
    """Whether no path of the change is one the sbt build compiles or reads at tip (OUT OF THE BUILD'S REACH); False when
    the build cannot be read."""
    if not may_be_out_of_reach(read_build(tree, tip), paths):
        return False
    files = _build_files(tree, tip)
    if not files:
        return False
    r = git(tree, "grep", "-l", "-F", *grep_names(paths), tip, "--", *files, check=False)
    return r.returncode == 1  # 0: the build names one of them (it may read it); else unreadable


def may_be_out_of_reach(build: dict[str, Any] | None, paths: list[str]) -> bool:
    """False when the build cannot be read, there are no paths, or a path is one the build compiles: a root file but
    Markdown (build.sbt, the Dockerfile ...) is the build's or read by it; source too."""
    if build is None or not paths:
        return False
    dirs = (set(build["projects"]) - {"."}) | set(BUILD_SHARED_DIRS) | {"project"}
    return not any(_in_build(p, dirs) for p in paths)


def grep_names(paths: list[str]) -> list[str]:
    """`-e <file name>` for each distinct file name of paths: git grep's patterns for the build files that name them."""
    return [a for p in sorted({os.path.basename(p) for p in paths}) for a in ("-e", p)]


def _named_build(tree: str, tip: str, builds: list[str], change_paths: list[str]) -> str | None:
    """A script, workflow or test (production code names the build file in comments only) naming one of the build files, in words, or None."""
    named = named_reader(tree, tip, builds, _outside_main_sources(change_paths))
    return f"{named[1]} names {named[0]}" if named else None


def _outside_main_sources(paths: list[str]) -> list[str]:
    """The paths that are not production sources."""
    return [p for p in paths if "/src/main/" not in p]


def _view_move(tree: str, tip: str, full_tip: str | None, change_paths: list[str], new: dict[str, list[str]] | None) -> str | None:
    """How the build's view moves for the change, or None when the change is out of the build's reach."""
    return None if out_of_build_reach(tree, tip, change_paths) else build_view_change(tree, full_tip, tip, change_paths, new)


def _build_view_moves(tree: str, tip: str, full_tip: str | None, change_paths: list[str], builds: list[str], new: dict[str, list[str]] | None) -> str | None:
    """How the build file's change moves the check the change passed, when its selection does not: a script, workflow or
    test reading the build file by name (production code names it in comments only), else the build's view moving -- unless
    the change is out of the build's reach."""
    return _named_build(tree, tip, builds, change_paths) or _view_move(tree, tip, full_tip, change_paths, new)


def _view_paths(build: list[str]) -> list[str]:
    """The build files main changed that the build's view is read from."""
    return [p for p in build if BUILD_VIEW_PATHS.match(p)]


def _selection_if(tree: str, tip: str, change_paths: list[str], builds: list[str]) -> dict[str, list[str]] | None:
    """The change's selection at tip when a build view file moved, else None."""
    return selection_at(tree, tip, tip, change_paths) if builds else None


def _view_moves_if(tree: str, tip: str, full_tip: str | None, change_paths: list[str], builds: list[str], new: dict[str, list[str]] | None) -> str | None:
    """How the build view files' change moves the check, when some changed; else None."""
    return _build_view_moves(tree, tip, full_tip, change_paths, builds, new) if builds else None


def _build_moves(tree: str, tip: str, full_tip: str | None, change_paths: list[str], builds: list[str], new: dict[str, list[str]] | None) -> str | None:
    """What the build files' change moves: the selection's change, else the build view's."""
    return selection_change(tree, full_tip, tip, change_paths, new=new) \
        or _view_moves_if(tree, tip, full_tip, change_paths, builds, new)


def _because_they_change(files: list[str], moves: str | None) -> str | None:
    """`they change <first file>, and <moves>` when moves is something, else None."""
    return f"they change {files[0]}, and {moves}" if moves else None


def build_file_reason(tree: str, tip: str, full_tip: str | None, change_paths: list[str], build: list[str]) -> str | None:
    """Why the build files main changed (`build`) force the change to be checked fully again -- they move what the change's
    paths select, or what the build file's view of them is -- or None."""
    builds = _view_paths(build)
    new = _selection_if(tree, tip, change_paths, builds)
    return _because_they_change(builds or build, _build_moves(tree, tip, full_tip, change_paths, builds, new))


def forced_reason(build: list[str]) -> str | None:
    """`they change <file>` for the first forcing path that is no selection nor build view path, else None."""
    other = [p for p in build if p not in SELECTION_PATHS and not BUILD_VIEW_PATHS.match(p)]
    return f"they change {other[0]}" if other else None
