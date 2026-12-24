# agentctl, part `queuerecheck`: what a recheck runs: out of the build's reach, minimal rechecks, per-file lints, one side compiled against the other.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
import subprocess
from typing import Any, Collection
from agentctl.procrunner import process_runner
from agentctl.ports import QueueEntry
from agentctl.core import print_error, git
from agentctl.repos import batching, precheck_hook
from agentctl.buildview import BUILD_VIEW_PATHS
from agentctl.queue import SELECTION_PATHS, forces_full_recheck, hook_query, named_reader, range_paths
from agentctl.generated import without_generated
from agentctl.queueknobs import knob_queue
from agentctl.textfiles import read_text
from agentctl.buildreach import build_file_reason


def _both_touch(tree: Any, landed_paths: Any, change_paths: Any) -> str | None:
    """The files both sides changed (a regenerated one aside: the ratchet judges it), in words, or None."""
    same = without_generated(tree, sorted(set(landed_paths) & set(change_paths)))
    if not same:
        return None
    return f"both touch {same[0]}" + (f" (+{len(same) - 1} more)" if len(same) > 1 else "")


def _named_deletion(tree: str, tip: str, deleted: list[str], readers: list[str], whose: str) -> str | None:
    """A file of `deleted` that a reader still names, in words (`whose` side deletes it), or None."""
    hit = named_reader(tree, tip, deleted, readers)
    return f"{whose} {hit[0]}, which {hit[1]} names" if hit else None


def _deleted_read(tree: Any, base: Any, moved: Any, tip: Any, landed_paths: Any, change_paths: Any) -> str | None:
    """A file one side deletes that the other side's files still name, in words, or None."""
    theirs, ours = range_paths(tree, base, moved, deleted=True), range_paths(tree, moved, tip, deleted=True)
    return _named_deletion(tree, tip, theirs, change_paths, "they delete") \
        or _named_deletion(tree, tip, ours, landed_paths, "it deletes")


def _forcing_paths(landed_paths: list[str]) -> list[str]:
    """The paths main landed that force a full recheck, sorted."""
    return sorted(p for p in landed_paths if forces_full_recheck(p))


def _forced_reason(build: list[str]) -> str | None:
    """`they change <file>` for the first forcing path that is no selection nor build view path, else None."""
    other = [p for p in build if p not in SELECTION_PATHS and not BUILD_VIEW_PATHS.match(p)]
    return f"they change {other[0]}" if other else None


def _build_reason_if(tree: str, tip: str, full_tip: str | None, change_paths: list[str], build: list[str]) -> str | None:
    """Why the forcing build files force a full recheck, when there are any; else None."""
    return build_file_reason(tree, tip, full_tip, change_paths, build) if build else None


def _after_forced(tree: str, base: str, moved: str, tip: str, landed_paths: list[str], change_paths: list[str],
                  full_tip: str | None, build: list[str]) -> str | None:
    """Why the change must be fully checked again once no path forces it outright: the build files, a shared file, a read deleted file."""
    return _build_reason_if(tree, tip, full_tip, change_paths, build) \
        or _shared_or_deleted(tree, base, moved, tip, landed_paths, change_paths)


def _shared_or_deleted(tree: str, base: str, moved: str, tip: str, landed_paths: list[str], change_paths: list[str]) -> str | None:
    """Why a file both sides changed, or one deleted that the other side names, forces a full recheck, or None."""
    return _both_touch(tree, landed_paths, change_paths) or _deleted_read(tree, base, moved, tip, landed_paths, change_paths)


def recheck_reason(tree: str, base: str, moved: str, tip: str, change_paths: list[str], full_tip: str | None = None):
    """(commits main moved by, why the change must be FULLY checked again or None) -- THE RULE (queue.py), of what landed in
    base..moved against the change's paths (moved..tip, the rebased change; tree checked out at tip). full_tip: the tip
    the full check passed, for SELECTION-AWARE."""
    n = len(git(tree, "rev-list", f"{base}..{moved}", check=False).stdout.split())
    landed_paths = range_paths(tree, base, moved)
    build = _forcing_paths(landed_paths)
    return n, _forced_reason(build) or _after_forced(tree, base, moved, tip, landed_paths, change_paths, full_tip, build)


# MINIMAL RECHECKS (the owner, 2026-11-20: "batch those as well ... so that rechecks are kept to a minimum"; that
# morning fix-red-2717 sat through a full re-check, then a verify round, after main moved by 12 commits). THE RULE (queue.py)
# decides between a FULL round and the combined tree's verify round; before this, a change main moved under always paid
# at least the verify round. Now a third answer: its VERDICT IS KEPT -- rebased and pushed, no round -- when no check the
# change's paths select reads a path main changed since its last check, by the hook's own path selection, read at the
# rebased tip: its compile plan (each test config compiles its module and every module upstream of it, so the two
# sides' plans meet where one side's code is compiled against the other's), its whole-tree ratchets (`--coupling-plan`,
# `--quality-plan`: any path either selects reads the whole production tree), its plan's checks (an area such as
# `identity`, `scripttests`, `drift`, ... -- but not the checks that read only the files they are handed,
# PER_FILE_CHECKS, whose shared file THE RULE already sees, nor `sbt`, which the plans above spell out), and its lint
# plan's path-selected specs (the standing `*` rows, which every push runs, read no path in particular). Two sides
# selecting one such check -> the verify round, as before, the check named (`read_overlap`); the rebase changing the
# change's own diff (its patch id: a merged generated row, a three-way pick) -> the verify round too
# (`own_diff_changed`). A hook without `--plan` and `--compile-plan` cannot say what its checks read: the verify round.
# The accepted risk is a standing lint or a basic line reading both sides (Main catches it), the risk the module-overlap
# rule takes. The push then skips the plan the change's checks passed (PREPUSH_SKIP) and the hook judges the red gate.
# Every decision -- a full round, a verify round, a kept verdict -- and why is kept on the change (`rechecks`) and
# printed by `land status <id>`.
READ_MODES = ("--compile-plan", "--coupling-plan", "--quality-plan", "--plan", "--lint-plan",
              "--script-test-plan")  # cheapest first
# PER TEST (2026-11-20): a hook answering --script-test-plan names the script self-tests a path selects; its `scripttests`
# plan word -- shared by any two script changes, 33 of 131 rechecks in 3 days -- is then read per test instead
SCRIPT_TESTS_CHECK, SCRIPT_TEST_MODE = "scripttests", "--script-test-plan"
WHOLE_TREE_MODES = ("--coupling-plan", "--quality-plan")
# PER-FILE LINTS (movies, 2026-11-21, landing-speed proposal 1): a hook answering --per-file-lints names, of the lint
# specs some paths select, those judging each file alone that the paths select by what the spec reads -- never by its
# own code. Both sides naming one is no overlap of its lint plan: the two meet in its verdict only through a file both
# change, which THE RULE rechecks in full, or through its code, which then selects it not "alone".
PER_FILE_MODE = "--per-file-lints"
PER_FILE_CHECKS = frozenset({"shellcheck", "actionlint", "eslint"})


def hook_text_modes(hook: str | None, flags: tuple[str, ...] = (PER_FILE_MODE,)) -> list[str]:
    """The flags the hook (a path) answers, of flags: a flag is never asked unless the hook has it."""
    try:
        text = read_text(hook or "")
    except OSError:
        return []
    return flags_answered(text, flags)


def flags_answered(hook_text: str, flags: tuple[str, ...]) -> list[str]:
    """The flags a hook's text answers (a `case` arm `<flag>)`)."""
    return [m for m in flags if f"{m})" in hook_text]


def hook_modes(hook: str | None) -> list[str]:
    """The dry-run modes of READ_MODES the hook (a path) answers."""
    return hook_text_modes(hook, READ_MODES)


def compiled_path(path: str):
    """Whether sbt compiles path or builds with it: a source file, or the build (a root *.sbt, project/)."""
    return path.endswith((".scala", ".java", ".sbt")) or path.startswith("project/")


SOURCE_CONFIGS = {"test": "Test", "it": "It", "page": "Page"}  # <module>/src/<dir>/ -> the config compiling it


def _config_word(parts: Any) -> str:
    """`<module>/<Config>/compile` of a path's split parts: its source dir's config, else the module's Test config."""
    config = SOURCE_CONFIGS.get(parts[2], "Test") if len(parts) > 3 and parts[1] == "src" else ""
    return f"{parts[0]}/{config}/compile"


def own_configs(plan: Collection[str], paths: list[str]) -> set[str]:
    """The configs of a compile plan (`<module>/<Config>/compile` words) standing for the paths' OWN code, as compiled:
    `<module>/src/test|it|page/` its config; `src/main/` (and fixtures) its module's Test config, which compiles main
    with it. A compiled path under no module of the plan (the build, project/) is every config of it; a config the plan
    does not name, every config of its module."""
    out = set()
    for p in paths:
        if not compiled_path(p):
            continue
        parts = p.split("/")
        module = {w for w in plan if w.split("/", 1)[0] == parts[0]} if len(parts) > 1 else set()
        if not module:
            return set(plan)
        word = _config_word(parts)
        out |= {word} if word in module else module
    return out


# ONE SIDE COMPILED AGAINST THE OTHER (2026-11-21: in 3 days, kept_verdicts 0 of every landing; 24 of the verify rounds
# run after main moved outside the change's files named the compile plan, most of them `e2e/Test/compile`): a compile
# plan names the configs compiling against the paths -- a module's own and those of every module downstream of it -- so
# ANY two code changes meet in e2e, which depends on everything, though neither side's code is compiled against the
# other's there (worker and web are independent; e2e's own sources are unchanged). The two sides' compiles interact only
# where one side's plan holds the config compiling the other side's OWN code (own_configs): common's plan holds
# web/Test/compile, which compiles a web change; worker's plan holds none of web's; a repochecks spec's plan holds
# worker/It/compile (worker's integration specs compile against repochecks' specs), which a worker/src/main change is
# not compiled in alone (worker/Test/compile stands for it, and the spec's plan does not hold it).
def compile_meets(hook: str | None, tree: str, mine: list[str], theirs: list[str]):
    """The configs where one side's code is compiled against the other's, as words; None when a plan is unreadable."""
    a, b = hook_query(hook, tree, "--compile-plan", mine), hook_query(hook, tree, "--compile-plan", theirs)
    if a is None or b is None:
        return None
    a, b = set(a), set(b)
    return (a & own_configs(b, theirs)) | (b & own_configs(a, mine))


def check_reads(hook: str | None, tree: str, mode: str, paths: list[str], standing: set[str], per_file: frozenset[str]) -> set[str] | None:
    """The checks of one dry-run mode that paths select, as words (MINIMAL RECHECKS); None when unreadable."""
    out = hook_query(hook, tree, mode, paths)
    if out is None:
        return None
    return checks_in_plan(mode, out, standing, per_file)


def checks_in_plan(mode: str, out: list[str], standing: set[str], per_file: frozenset[str]) -> set[str]:
    """The checks a dry-run mode's answer `out` names, as words: the whole-tree ratchets as one, `--plan` less the checks
    judging each file alone, `--lint-plan` less the standing rows."""
    if mode in WHOLE_TREE_MODES:
        return {"the whole production tree"} if out else set()
    if mode == "--plan":
        return set(out) - per_file
    if mode == "--lint-plan":
        return set(out) - standing
    return set(out)


def _reads_main(mode: str, both: Any) -> str | None:
    """`both`, the checks both sides select by mode, in words (at most three named), or None when there are none."""
    both = sorted(both)
    if not both:
        return None
    return (f"its {mode.lstrip('-')} reads what main changed: {', '.join(both[:3])}"
            + (f" (+{len(both) - 3} more)" if len(both) > 3 else ""))


def per_file_checks(modes: list[str]) -> frozenset[str]:
    """The checks that judge each file alone (a shared file is THE RULE's, not a check both sides read): the per-file
    lints, `sbt` when the hook cannot say what its whole-tree ratchets read (one check both sides may share), and the
    script self-tests when the hook names them per test."""
    return PER_FILE_CHECKS | ({"sbt"} if all(m in modes for m in WHOLE_TREE_MODES) else set()) \
        | ({SCRIPT_TESTS_CHECK} if SCRIPT_TEST_MODE in modes else set())


class OverlapRead:
    """What the two sides' checks read, mode by mode (read_overlap's rounds): a method per kind of read -- the hook's own
    plans (`read_plans`), the compile plan, and the checks of any other mode."""

    def __init__(self, hook: Any, tree: Any, modes: Any, change_paths: Any, landed_paths: Any) -> None:
        self.hook, self.tree, self.modes = hook, tree, modes
        self.change_paths, self.landed_paths = change_paths, landed_paths
        self.standing: set[str] = set()
        self.per_file: frozenset[str] = frozenset()
        self.per_file_mode = False

    def read_plans(self) -> str | None:
        """The standing lint rows, the checks that judge each file alone, and whether the hook names per-file lints; why
        the lint plan cannot be read, or None."""
        standing = self.standing_rows()
        if standing is None:
            return "its lint plan cannot be read"
        self.standing = standing
        self.per_file = per_file_checks(self.modes)
        self.per_file_mode = PER_FILE_MODE in hook_text_modes(self.hook)
        return None

    def standing_rows(self) -> set[str] | None:
        """The hook's standing lint rows (none when it has no lint plan); None when its lint plan cannot be read."""
        if "--lint-plan" not in self.modes:
            return set()
        standing = hook_query(self.hook, self.tree, "--lint-plan", [])
        return None if standing is None else set(standing)

    def overlap(self, mode: str) -> str | None:
        """Why the change's checks of this mode must run again, or None."""
        return self.compile_overlap() if mode == "--compile-plan" else self.check_overlap(mode)

    def compile_overlap(self) -> str | None:
        both = compile_meets(self.hook, self.tree, self.change_paths, self.landed_paths)
        if both is None:
            return "its compile-plan cannot be read"
        return _reads_main("--compile-plan", both)

    def check_overlap(self, mode: str) -> str | None:
        mine = check_reads(self.hook, self.tree, mode, self.change_paths, self.standing, self.per_file)
        theirs = check_reads(self.hook, self.tree, mode, self.landed_paths, self.standing, self.per_file) if mine else set()
        both = _both_known(mine, theirs)
        if both is None:
            return _cannot_read(mode)
        return self._meeting(mode, both)

    def _meeting(self, mode: str, both: set[str]) -> str | None:
        """The overlap of the checks both sides select by mode, less what per-file lints judge alone."""
        if self._judged_alone(mode, both):
            return self._without_alone(mode, both)
        return _reads_main(mode, both)

    def _judged_alone(self, mode: str, both: set[str]) -> bool:
        """Whether some lint specs of both sides may be judged each file alone."""
        return mode == "--lint-plan" and bool(both) and self.per_file_mode

    def _alone_both(self) -> set[str] | None:
        """The per-file lints both sides select; None when either answer cannot be read."""
        alone_change = hook_query(self.hook, self.tree, PER_FILE_MODE, self.change_paths)
        alone_landed = hook_query(self.hook, self.tree, PER_FILE_MODE, self.landed_paths)
        return _both_known(alone_change, alone_landed)

    def _without_alone(self, mode: str, both: set[str]) -> str | None:
        """PER-FILE LINTS: judged alone, a spec meets both sides only by a shared file or its code."""
        alone = self._alone_both()
        if alone is None:
            return _cannot_read(PER_FILE_MODE)
        return _reads_main(mode, both - alone)


def _cannot_read(mode: str) -> str:
    """The words for a dry-run mode's answer that cannot be read."""
    return f"its {mode.lstrip('-')} cannot be read"


def _both_known(mine: Collection[str] | None, theirs: Collection[str] | None) -> set[str] | None:
    """The checks both answers hold; None when either answer is unreadable."""
    return None if mine is None or theirs is None else set(mine) & set(theirs)


def _no_plan_reason(modes: list[str]) -> str | None:
    """Why the hook cannot say what its checks read (it answers no `--plan` or `--compile-plan`), or None."""
    return None if "--plan" in modes and "--compile-plan" in modes else "the hook has no plan saying what its checks read"


def _nothing_to_compare(landed_paths: list[str], change_paths: list[str]) -> bool:
    """Whether either side changed no path."""
    return not landed_paths or not change_paths


def _first_overlap(reading: OverlapRead, modes: list[str]) -> str | None:
    """Why the lint plan cannot be read, else the first mode's overlap in words, or None."""
    return reading.read_plans() or next(filter(None, map(reading.overlap, modes)), None)


def _overlap_in(hook: str | None, tree: str, modes: list[str], landed_paths: list[str], change_paths: list[str]) -> str | None:
    """The overlap of what the two sides' checks read through the hook's plans, or None when there are no paths."""
    if _nothing_to_compare(landed_paths, change_paths):
        return None
    return _first_overlap(OverlapRead(hook, tree, modes, change_paths, landed_paths), modes)


def read_overlap(tree: str, landed_paths: list[str], change_paths: list[str]):
    """Why the change's checks must run again over what main changed meanwhile (landed_paths): a check both sides'
    paths select, in words -- or None when none is (its verdict is kept). MINIMAL RECHECKS, above; tree is checked out
    at the rebased tip."""
    hook = precheck_hook(tree)
    modes = hook_modes(hook)
    return _no_plan_reason(modes) or _overlap_in(hook, tree, modes, landed_paths, change_paths)


def patch_id_word(returncode: int, stdout: str) -> str | None:
    """The patch id `git patch-id` printed (its first word; "" for an empty diff), None when it failed."""
    return (stdout.split() or [""])[0] if returncode == 0 else None


def _run_patch_id(tree: str, a: str, b: str, diff: str) -> str | None:
    """The patch id of the diff of a..b as `git patch-id` prints it; None (told) when git cannot be run."""
    try:
        r = process_runner().run(["git", "patch-id", "--stable"], cwd=tree, input=diff, capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:  # an unreadable git is told: the recheck then runs in full
        print_error(f"patch-id of {a[:10]}..{b[:10]}: unreadable ({str(e)[:160]})")
        return None
    return patch_id_word(r.returncode, r.stdout)


def _patch_id_of(tree: str, a: str, b: str) -> str | None:
    """The patch id of the diff a..b; None when the diff or its id cannot be read."""
    diff = git(tree, "diff", "--no-renames", "--binary", a, b, check=False)
    if diff.returncode != 0:
        return None
    return _run_patch_id(tree, a, b, diff.stdout)


def own_diff_changed(tree: str, base: str, tip: str, moved: str, new_head: str):
    """Whether rebasing the change (base..tip) onto moved (moved..new_head) changed its own diff: their patch ids
    differ (MINIMAL RECHECKS: a generated row merged, a three-way pick). True when either cannot be read."""
    old, new = _patch_id_of(tree, base, tip), _patch_id_of(tree, moved, new_head)
    return old is None or new is None or old != new


RECHECK_LOG_MAX = 12  # the rounds and kept verdicts a change keeps (`land status <id>` prints them)


def recheck_logged(e: QueueEntry, kind: str, why: object, main: str | None, at: float):
    """e's recheck log with one more decision: a `full` round, a `verify` round or a `kept` verdict, why, on which
    main, at `at`."""
    return (list(e.get("rechecks") or [])[-(RECHECK_LOG_MAX - 1):]
            + [{"at": int(at), "kind": kind, "main": (main or "")[:10], "why": str(why)[:300]}])


def _kept_on_main(repo: str, base: str, tip: str, main: str) -> bool:
    """Whether the change checked at base keeps its verdict on main: something landed, no landed path forces a recheck, no
    file is shared and no check reads what landed."""
    landed, mine = range_paths(repo, base, main), range_paths(repo, base, tip)
    return _landed_clear(repo, landed, mine) and read_overlap(repo, landed, mine) is None


def _landed_clear(repo: str, landed: list[str], mine: list[str]) -> bool:
    """Whether paths landed, none forces a full recheck and none is shared with the change (a regenerated file aside)."""
    return _landed_unforced(landed) and not without_generated(repo, sorted(set(landed) & set(mine)))


def _landed_unforced(landed: list[str]) -> bool:
    """Whether some path landed and none of them forces a full recheck."""
    return bool(landed) and not any(forces_full_recheck(p) for p in landed)


def _memo_key(e: QueueEntry, main: str | None) -> tuple[str, str, str, str] | None:
    """The memo key (entry id, tip, checked base, main) of a verdict checked at a base for the entry's tip, when all
    three are known and main moved; else None."""
    base, tip = e.get("checked_base"), e.get("tip")
    return (e["id"], tip, base, main) if base and tip and main and base != main else None


def _kept_known(repo: str, known: dict[tuple[str, str, str, str], bool], key: tuple[str, str, str, str]) -> bool:
    """The memo's answer for key (entry id, tip, checked base, main), worked out and kept when it is new."""
    if key not in known:
        known[key] = _kept_on_main(repo, key[2], key[1], key[3])
    return known[key]


def verdict_kept(repo: str, e: QueueEntry, main: str | None, known: dict[tuple[str, str, str, str], bool]):
    """Whether checked change e would keep its verdict on main (MINIMAL RECHECKS) as the repo reads it now -- no
    shared file, no forcing path, no check reading what landed -- so it pushes alone rather than waiting for a push
    batch's verify round. Its push decides again, at its rebased tip (_push_change). `known`: the caller's memo,
    (entry id, tip, checked base, main) -> this answer."""
    key = _memo_key(e, main)
    if key is None:
        return False
    return _kept_known(repo, known, key)


def same_change_source(e: QueueEntry, worktree: str | None, branch: str | None):
    """Whether entry e came from this worktree and branch (an entry from before branches were recorded: the worktree)."""
    if os.path.realpath(e.get("worktree") or "") != os.path.realpath(worktree or ""):
        return False
    return not e.get("branch") or not branch or e["branch"] == branch


def queue_mode(repo: str, a: argparse.Namespace):
    """Whether land queues: a repo whose hook can check a change apart (movies), unless --follow / --no-watch
    (scripts) or AGENTCTL_QUEUE=0. A dispatched red fixer queues too (RED FIX LANDS THROUGH THE QUEUE, below)."""
    return queueing_allowed(a, knob_queue()) and batching(repo)


def queueing_allowed(a: argparse.Namespace, queue_knob: str) -> bool:
    """Neither --follow nor --no-watch was given, and AGENTCTL_QUEUE is not 0."""
    return not (getattr(a, "follow", False) or getattr(a, "no_watch", False)) and queue_knob != "0"
