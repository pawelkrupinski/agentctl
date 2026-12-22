"""WHAT A BUMP DECIDES, pure: the pin read back, the commands a consumer's row implies, the commit message, the summary table
and the exit code (`bump_run.py` runs them, `bump_cli.py` wires it)."""
from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Dict, List, Mapping, Optional, Tuple

from ratchets.bump_table import COMMAND, PLAIN, SUBMODULE, Consumer
from ratchets.bump_ports import Reply
from ratchets.release_tags import judge_ci, release_commits, tag_of_commit

EXIT_STOPPED, EXIT_UNREAD, COULD_NOT_TELL = 1, 2, 2
GITLINK_MODE = "160000"


@dataclass(frozen=True)
class Row:
    """A repository's summary line; `status` is done, skipped, stopped (exit 1) or unread (could not tell, exit 2)."""
    name: str
    status: str
    pin: str = ""
    parity: str = "-"
    checks: str = "-"
    result: str = ""


PARITY_SAMPLE = 10  # `{sample}`: how many of the consumer's recent ranges a verdicts stage judges in a bump (the CI parity keeps its 200)
UNEXPLAINED_SHOWN = 30


@dataclass(frozen=True)
class StepOutcome:
    """One parity step's answer: its command's first line, exit code, the step's own one-line report and its whole output."""
    label: str
    code: int
    report: str = ""
    text: str = ""


def fill(text: str, tag: str, run: str, tree: str = "") -> str:
    return text.replace("{tag}", tag).replace("{run}", run).replace("{library}", f"{run}/library").replace("{tree}", tree)


def fill_row(text: str, tag: str, run: str, tree: str, expected: str) -> str:
    """`fill` of a consumer's row, with its `{expected}` path and the verdicts stage's `{sample}` count too."""
    return fill(text, tag, run, tree).replace("{expected}", expected).replace("{sample}", str(PARITY_SAMPLE))


def parity_summary(outcomes: List[StepOutcome]) -> Optional[Tuple[str, int]]:
    """Every parity step ran; (the summary naming each step's verdict and every UNEXPLAINED line, the worst exit code: 1 a difference
    beats 2 could not tell) or None when all passed. The first line is the one the table shows."""
    failed = [o for o in outcomes if o.code != 0]
    if not failed:
        return None
    code = EXIT_STOPPED if any(o.code != COULD_NOT_TELL for o in failed) else COULD_NOT_TELL
    verdicts = ", ".join(f"{o.label} ({'could not tell' if o.code == COULD_NOT_TELL else f'differs, rc {o.code}'})" for o in failed)
    return "\n".join([f"parity: {len(failed)} of {len(outcomes)} steps failed: {verdicts}"] + [line for o in failed for line in step_lines(o)]), code


def step_lines(outcome: StepOutcome) -> List[str]:
    """A failed step's report line, then every UNEXPLAINED line it printed (the tail of its output when it printed none)."""
    found = [line for line in outcome.text.splitlines() if "UNEXPLAINED" in line]
    shown = found[:UNEXPLAINED_SHOWN] or outcome.text.rstrip().splitlines()[-5:]
    more = [f"    ... and {len(found) - UNEXPLAINED_SHOWN} more UNEXPLAINED"] if len(found) > UNEXPLAINED_SHOWN else []
    return [f"  {outcome.report or f'{outcome.label}: rc {outcome.code}'}"] + [f"    {line}" for line in shown] + more


def read_pin_command(consumer: Consumer) -> str:
    wanted = f"git ls-tree origin/main {consumer.pin_value}" if consumer.pin_kind == SUBMODULE else consumer.current
    return f"git fetch --quiet origin && {wanted}"


def current_pin(consumer: Consumer, output: str, commits: Mapping[str, str]) -> Optional[str]:
    """The release the repository pins from `read_pin_command`'s output: a gitlink's commit named by its tag (else its short
    commit), or the last line a `command` pin printed. None when the output says nothing."""
    if consumer.pin_kind == COMMAND:
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        return lines[-1] if lines else None
    cells = output.split()
    if len(cells) < 3 or cells[0] != GITLINK_MODE:
        return None
    return tag_of_commit(commits, cells[2]) or cells[2][:8]


def pin_script(consumer: Consumer) -> str:
    """The move of a submodule pin (a `command` pin is the row's own command)."""
    path = consumer.pin_value
    return (f"git -C {path} fetch --quiet origin 'refs/tags/{{tag}}:refs/tags/{{tag}}'\ngit -C {path} checkout --quiet {{tag}}"
            if consumer.pin_kind == SUBMODULE else consumer.pin_value)


def worktree_script(consumer: Consumer, tag: str) -> str:
    """The command making the worktree; its last output line is the path."""
    if consumer.worktree_kind != PLAIN:
        return consumer.worktree_value
    tree = f"{consumer.worktree_value}/{consumer.name}-ratchets-{tag}"
    return f"git fetch --quiet origin\ngit worktree add --quiet -b ratchets-bump-{tag} {tree} origin/main\necho {tree}"


def commit_message(consumer: Consumer, tag: str, pin: str, skipped: str = "") -> str:
    """`skipped` (why the parity rows were not run) replaces the parity claim: the message never says a step passed that did not run."""
    judged = f"{skipped[0].upper()}{skipped[1:]} ({consumer.name}, pinned {pin} against {tag}); the repository's own checks passed." if skipped else (
        f"Parity ({consumer.name}, pinned {pin} against {tag}): every parity step passed, and the repository's own checks.")
    body = f"{judged}\nMoved by `ratchets-bump {tag}`."
    return "\n\n".join(filter(None, (consumer.subject.replace("{tag}", tag), body, consumer.trailer))) + "\n"


def land_hint(consumer: Consumer, tree: str) -> str:
    return f"cd {tree} && " + " && ".join(consumer.land) if consumer.land else f"nothing to run: no `land` row for {consumer.name}"


def table(rows: List[Row]) -> List[str]:
    cells = [("repo", "from -> to", "parity", "checks", "result")] + [
        (row.name, row.pin, row.parity, row.checks, f"{row.status}: {row.result}" if row.result else row.status) for row in rows]
    widths = [max(len(line[index]) for line in cells) for index in range(4)]
    return ["  ".join(cell.ljust(width) for cell, width in zip(line, widths)) + f"  {line[4]}" for line in cells]


def exit_code(rows: List[Row]) -> int:
    statuses = {row.status for row in rows}
    return EXIT_STOPPED if "stopped" in statuses else EXIT_UNREAD if "unread" in statuses else 0


def tail(text: str, lines: int = 15) -> str:
    return "\n".join(text.rstrip().splitlines()[-lines:])


def coverage_problems(found: List[str], rows: List[str]) -> List[str]:
    """What is wrong with the table against the repositories found pinning the library: none found (a scan that sees nothing
    proves nothing), one with no row (it would be left behind), or a row the scan did not find."""
    if not found:
        return ["the scan found no repository pinning the library (a scan that sees nothing proves nothing)"]
    return ([f"{path} pins the library but has no row in the consumers table" for path in found if path not in rows]
            + [f"{path} has a row but the scan did not find its pin" for path in rows if path not in found])


def pins_library(tree_paths: str, gitmodules: str, library: str, submodule_path: str = "vendor/ratchets") -> bool:
    """Whether a repository's origin/main pins the library: a gitlink or tree at `vendor/ratchets`, a VENDORED.tsv, or a
    .gitmodules naming it (`tree_paths` is `git ls-tree -r --name-only`, one path a line)."""
    paths = tree_paths.splitlines()
    return (any(path == submodule_path or path.startswith(submodule_path + "/") or path.rsplit("/", 1)[-1] == "VENDORED.tsv"
                for path in paths) or library in gitmodules)


def tags_from(reply: Reply, url: str) -> Dict[str, str]:
    """{tag: commit} of `git ls-remote --tags`; ValueError when it failed or lists no release."""
    found = release_commits(reply.out) if reply.code == 0 else {}
    if not found:
        raise ValueError(f"cannot read the release tags of {url} (git ls-remote rc {reply.code}): {tail(reply.text, 3)}")
    return found


def ci_from(reply: Reply, slug: str, commit: str) -> Tuple[str, str]:
    """judge_ci of gh's JSON runs for `commit`; ValueError when gh did not answer a list."""
    runs = json_list(reply.out) if reply.code == 0 else None
    if runs is None:
        raise ValueError(f"cannot read the CI runs of {slug}@{commit[:8]} (gh rc {reply.code}): {tail(reply.text, 3)}")
    return judge_ci(runs)


def json_list(text: str) -> Optional[List[Any]]:
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, list) else None


def listing_pins(listing: Reply, modules: Reply, library: str) -> bool:
    """Whether the repository's origin/main pins the library; a listing that failed (no origin/main there) pins nothing."""
    return listing.code == 0 and pins_library(listing.out, modules.out if modules.code == 0 else "", library)
