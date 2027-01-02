"""THE BASELINE RATCHET ENGINE every quality ratchet shares (js_quality_ratchet.py, py_quality_ratchet.py, the Scala
quality_ratchet.py; coupling_ratchet.py reads its baselines through parse_rows too). Each hands in a `Spec` -- its baseline,
its kinds under their trailers, which files it holds -- and gets the one check and the one update:

  - a measured row past its baseline row fails, and a key without one past its kind's limit (a NEW function, file, clone,
    cycle); the measure's limit may not rise past the baseline's; only HELD rows count (the spec's held paths);
  - a row whose source git renamed (`git diff -M`) keeps its row at the new path when its value does not rise;
  - the baseline grows (a row added or raised, a limit raised) only in a commit changing it that carries the kind's
    trailer in its final trailer block (trailers.py, THE ATTRIBUTION RULE); a fall needs none, and `update` records it;
  - THE FALL LOCK (the owner, 2026-11-28): a measured row BELOW its baseline row (or gone) fails until the baseline
    records it (`refused_falls`, which the Scala quality and coupling ratchets call too);
  - an UNADMITTED kind (`Spec.unadmitted`) may not rise in the baseline at all, whatever trailer the commit carries, and
    `update` records no rise of one;
  - THE NEW-CODE RULE (the owner, 2026-12-16: "fix all or exempt with reason"): a spec's EXCEPTION TABLE (`Spec.exceptions`,
    `<kind><TAB><key><TAB><added><TAB><why><TAB><limit>`) keeps keys on purpose: each of the spec's kinds, held files and
    language (`Spec.exception_owns`) never reaches the baseline and is held to its row's LIMIT instead
    (coupling_reasons.kept_split); the rows' date, why and trailer are the table's own check (exemptions.refusals);
  - `Spec.follows` says where a key that is no path went (the Scala family ratchet's root FQNs), `Spec.fresh` admits a NEW
    row past its limit (a new family within its score), `Spec.records_every_row` records every row of its kinds;
  - a STRICT row (the Python ratchet's migrated tools) past a limit fails whatever the baseline or a trailer says;
  - a `Coupling: split of <X> into <A>[, <B>]` commit's own Coupling rises are judged by the spec's `split_check` (the
    design rules' split credit, splits.py): a proven importer's fan-out is admitted, nothing else (`Spec.trailer_prefix`).

A row is `kind<TAB>key<TAB>value`, `limit<TAB>kind<TAB>value` a kind's limit; `#` lines are comments."""
from __future__ import annotations

import dataclasses
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Tuple, TypeVar

from ratchets import floors
from ratchets import frame_text
from ratchets import measured_rows
from ratchets import overlap
from ratchets.checkout import Checkout
from ratchets import reasons as coupling_reasons
from ratchets import trailers
from ratchets import tool_git
from ratchets.seams.tool_files import Files
from ratchets.git_renames import Renames
from ratchets.renames import FAMILY_COMPONENTS, FAMILY_KINDS, Follows, moved_family, moved_from, moved_key, new_family_within_limit
from ratchets import table_text

__all__ = ["FAMILY_COMPONENTS", "FAMILY_KINDS", "Follows", "moved_family", "moved_from", "moved_key", "new_family_within_limit"]  # re-exported

# admission_sentence's three answers (gate_frames.py reads them back out of a printed hint)
ADMITS_NOTHING = "NO trailer adds or raises a row, nor a limit"
ADMITS_EVERY_KIND = "a row or a limit rises only in a commit carrying its kind's trailer"
ADMITS_SOME_KINDS = "NO trailer raises {kinds}; the other kinds rise only in a commit carrying their trailer"

Rows = Dict[Tuple[str, str], float]
Grown = Tuple[str, str, Optional[float], float]   # kind, key, its row before (None: none), its row after
Rows1 = Dict[str, float]
N = TypeVar("N", int, float)


@dataclass(frozen=True)
class Spec:
    title: str                                # "JS/TS QUALITY": what the messages call the measure
    tool: str                                 # "js quality": the lower-case name its own lines start with
    baseline: str                             # the checked-in baseline, relative to the checkout
    header: str                               # the comment block `update` writes first
    hint: str                                 # what to do about a violation
    update_command: str                       # the command that rewrites the baseline
    held_rows: str                            # "production rows past a limit; ...": what the held count counts
    trailers: Dict[str, Tuple[str, ...]]      # trailer -> the kinds it admits
    held: Callable[[str], bool]               # whether one file or directory of a key is held
    strict: Callable[[str], bool] = lambda _: False  # a held part that may have NO row past a limit, trailer or not
    strict_hint: str = ""                     # what to do about a strict row
    # (sha, its `split of` value, its step's Coupling rises) -> the rises its split does not excuse; None: no split rule
    split_check: Optional[Callable[[str, List[str], List["Grown"]], List[str]]] = None
    unadmitted: Tuple[str, ...] = ()          # kinds no trailer admits a rise of (the shell gate's all, nosync's sync-use)
    number: Callable[[str], float] = float    # how a row's value is read (the Scala ratchets' integers: a whole number or an error)
    follows: Callable[[], "Follows"] = lambda: Renames()  # where a vanished key's sources went (git's renames of paths by default)
    # (kind, key, old rows, new rows, follows) -> whether a row new in `new` is admitted past its kind's limit
    fresh: Callable[[str, str, "Rows", "Rows", "Follows"], bool] = lambda kind, key, old, new, follows: False
    records_every_row: Tuple[str, ...] = ()   # the kinds whose every measured row is recorded, not only those past a limit
    exceptions: str = ""                      # the exception table whose dated rows hold a key instead of the baseline (several: their paths joined by ":")
    exception_owns: Callable[[str], bool] = lambda key: True  # whether a table row's key is this spec's language's
    trailer_prefix: Tuple[Tuple[str, str], ...] = ()  # (trailer, prefix): only a value starting so counts (`Coupling`, `split of`)
    held_everywhere: Tuple[str, ...] = ()     # kinds held wherever their key lies, `held` aside (a family's rows, tests included)
    order: Tuple[str, ...] = ()               # the kinds in the order `update` writes them, whatever the trailers admit (default: `kinds`)
    late_kinds: Tuple[str, ...] = ()          # kinds added after consumers' baselines: `check` holds one once the baseline has its `limit` row

    def read(self, text: str) -> "Rows":
        """The rows of a baseline's (or a measure's) text, each value read by the spec's `number`."""
        return parse_rows(text, self.number)

    @property
    def kinds(self) -> Tuple[str, ...]:
        """Every kind the baseline holds: those `order` names first, then the unadmitted ones, then the trailers' (each once)."""
        return tuple(dict.fromkeys(self.order + self.unadmitted + tuple(kind for kinds in self.trailers.values() for kind in kinds)))

    @property
    def admitted(self) -> Dict[str, Tuple[str, ...]]:
        """The trailers' kinds a trailer may admit a rise of: never an unadmitted kind, whatever a trailer says."""
        return {trailer: tuple(k for k in kinds if k not in self.unadmitted) for trailer, kinds in self.trailers.items()}


def without(spec: Spec, kinds: Tuple[str, ...]) -> Spec:
    """`spec` holding none of `kinds`."""
    def kept(all_of: Tuple[str, ...]) -> Tuple[str, ...]:
        return tuple(kind for kind in all_of if kind not in kinds)
    return dataclasses.replace(spec, trailers={trailer: kept(of) for trailer, of in spec.trailers.items()},
                               unadmitted=kept(spec.unadmitted), order=kept(spec.order))


def pending_kinds(spec: Spec, baseline: Rows) -> Tuple[str, ...]:
    """The late kinds the baseline does not opt in yet: no `limit` row of them."""
    return tuple(kind for kind in spec.late_kinds if kind in spec.kinds and ("limit", kind) not in baseline)


def opted_out(spec: Spec, pending: Tuple[str, ...], ranges: List[str], repo: tool_git.GitRepo) -> List[str]:
    """`<range>: <kind>` for each pending kind a range's start did hold: opting a kind out again is no opt-in left to make."""
    starts = [(rng, trailers.text_at(rng.split("..")[0], spec.baseline, repo)) for rng in ranges] if pending else []
    return [f"{rng}: {kind}" for rng, text in starts if text for kind in pending if ("limit", kind) in spec.read(text)]


def parse_rows(text: str, number: Callable[[str], N]) -> Dict[Tuple[str, str], N]:
    """`kind<TAB>key<TAB>value` rows, each value read by `number` (`float` here; the Scala ratchets' `int`), `#` lines
    and blank ones skipped; a malformed line is a ValueError naming it."""
    rows: Dict[Tuple[str, str], N] = {}
    for n, line in table_text.data_lines(text):
        parts = line.split("\t")
        try:
            if len(parts) != 3:
                raise ValueError
            rows[(parts[0], parts[1])] = number(parts[2])
        except ValueError:
            raise ValueError(f"line {n}: not `kind<TAB>key<TAB>value`: {line!r}") from None
    return rows


def parse(text: str) -> Rows:
    return parse_rows(text, float)


def show(value: float) -> str:
    return str(int(value)) if value == int(value) else f"{value:g}"


def gated(spec: Spec, key: str) -> bool:
    """A row is held when one of its key's files (or directories) is."""
    return any(spec.held(p) for p in key.split("|"))


def held_row(spec: Spec, kind: str, key: str) -> bool:
    """Whether a row of `kind` is held: its kind is held wherever it lies, or one of its key's files (or directories) is."""
    return kind in spec.held_everywhere or gated(spec, key)


def of_kind(spec: Spec, rows: Rows, kind: str) -> Dict[str, float]:
    return {key: value for (k, key), value in rows.items() if k == kind and held_row(spec, kind, key)}


def limit_of(rows: Rows, kind: str) -> float:
    if ("limit", kind) not in rows:
        raise ValueError(f"no `limit<TAB>{kind}<TAB>N` row")
    return rows[("limit", kind)]


ANY_NEW = float("-inf")   # a `limit` for past_rows: a key with no baseline row is past it, whatever its value (frozen kinds)


def past_rows(base: Mapping[str, N], now: Mapping[str, N], limit: float,
              credited: Callable[[str, N], bool]) -> List[Tuple[str, N, Optional[N]]]:
    """THE ONE COMPARE of a kind's rows (every ratchet's, the Scala coupling one's too): `(key, value, its baseline row)` for
    each row of `now` past its baseline row, and `(key, value, None)` for each without one past `limit` that `credited`
    (a move: the key's row carried over under a new name) does not excuse. Sorted by key."""
    out: List[Tuple[str, N, Optional[N]]] = []
    for key, value in sorted(now.items()):
        if key in base:
            if value > base[key]:
                out.append((key, value, base[key]))
        elif value > limit and not credited(key, value):
            out.append((key, value, None))
    return out


def fallen_rows(base: Mapping[str, N], now: Mapping[str, N]) -> List[Tuple[str, N, Optional[N]]]:
    """THE ONE FALL of a kind's rows: `(key, its baseline row, its measured value or None when it has none)` for each baseline
    row the measure is below (a missing row counts 0). Sorted by key."""
    return [(key, value, now.get(key)) for key, value in sorted(base.items()) if now.get(key, 0) < value]


def kind_violations(spec: Spec, current: Rows, baseline: Rows, kind: str, renames: Follows) -> List[str]:
    out: List[str] = []
    limit = limit_of(baseline, kind)
    if limit_of(current, kind) > limit:
        out.append(f"the measure's {kind} limit {show(limit_of(current, kind))} is past the baseline's {show(limit)}")
    base, now = of_kind(spec, baseline, kind), of_kind(spec, current, kind)
    def credited(k: str, v: float) -> bool:
        return moved_from(k, v, base, now, renames) is not None or spec.fresh(kind, k, baseline, current, renames)
    for key, value, was in past_rows(base, now, limit, credited):
        out.append(f"{kind} {key}: {show(value)}, past its baseline {show(was)}" if was is not None
                   else f"{kind} {key}: {show(value)}, past the limit {show(limit)} (no baseline row)")
    return out


def violations(spec: Spec, current: Rows, baseline: Rows, renames: Follows) -> List[str]:
    return [v for kind in spec.kinds for v in kind_violations(spec, current, baseline, kind, renames)]


def strict_violations(spec: Spec, current: Rows) -> List[str]:
    """The measured rows past a limit in a strict path: refused whatever the baseline says."""
    return [f"{kind} {key}: {show(value)}, past the limit {show(limit_of(current, kind))}"
            for (kind, key), value in sorted(current.items())
            if kind in spec.kinds and kind not in FAMILY_KINDS  # a family is frozen by its own rows (it has no `no row` case)
            and any(spec.held(part) and spec.strict(part) for part in key.split("|"))]


def carried(key: str, value: float, before: Rows1, after: Rows1, renames: Follows) -> bool:
    """Whether the row `key` is no addition: a renamed source's row, carried over at or below its old value."""
    return key not in before and moved_from(key, value, before, after, renames) is not None


def opted_in(kind: str, old: Rows, new: Rows) -> bool:
    """Whether this change opts `kind` in: the old baseline held no `limit` row of it and the new one does (a bump that adds a kind records
    its limit row and today's sites in one `update`). Its first sites are no growth; they only fall from here."""
    return ("limit", kind) not in old and ("limit", kind) in new


def grown_rows(spec: Spec, kind: str, old: Rows, new: Rows, renames: Follows) -> List[Grown]:
    """The rows of `kind` added past the old limit or raised from `old` to `new` (a renamed source's carried row aside).
    A kind opted in by this change has no growth (see `opted_in`)."""
    old_limit = old.get(("limit", kind))
    if opted_in(kind, old, new):
        return []
    allowed = old_limit if old_limit is not None else limit_of(new, kind)
    before, after = of_kind(spec, old, kind), of_kind(spec, new, kind)
    admitted = {key for key in after if key not in before and spec.fresh(kind, key, old, new, renames)}  # a new family within its score
    return [(kind, key, before.get(key), value) for key, value in sorted(after.items()) if key not in admitted
            if value > before.get(key, allowed) and not carried(key, value, before, after, renames)]


def kind_growth(spec: Spec, kind: str, old: Rows, new: Rows, renames: Follows) -> List[str]:
    out: List[str] = []
    old_limit = old.get(("limit", kind))
    new_limit = limit_of(new, kind)
    if old_limit is not None and new_limit > old_limit:
        out.append(f"limit {kind} raised {show(old_limit)} -> {show(new_limit)}")
    allowed = old_limit if old_limit is not None else new_limit
    for _kind, key, was, value in grown_rows(spec, kind, old, new, renames):
        out.append(f"{kind} {key} raised {show(was) if was is not None else f'<={show(allowed)}'} -> {show(value)}")
    return out


def growth(spec: Spec, kinds: Tuple[str, ...], old: Rows, new: Rows, renames: Follows) -> List[str]:
    """How the baseline grew in `kinds` from `old` to `new`: a limit raised, a row added past the old limit or raised
    (a row a renamed source carried over, at or below its old value, is no addition)."""
    return [g for kind in kinds for g in kind_growth(spec, kind, old, new, renames)]


def falls(spec: Spec, current: Rows, baseline: Rows) -> List[str]:
    """The rows the baseline does not record yet: each fall, and for a spec recording every row, each row new or gone."""
    out: List[str] = []
    for kind in spec.kinds:
        base, now = of_kind(spec, baseline, kind), of_kind(spec, current, kind)
        out += [f"{kind} {key} {show(value)} -> {show(now) if now is not None else 'within the limit'}"
                for key, value, now in fallen_rows(base, now)]
        if kind in spec.records_every_row:
            out += [f"{kind} {key} {show(value)} -> gone" for key, value in sorted(base.items()) if key not in now and value <= 0]
            out += [f"{kind} {key} new at {show(value)}" for key, value in sorted(now.items()) if key not in base]
    return out


def unjustified_growth(spec: Spec, rng: str, baseline: Rows, renames: Follows, repo: tool_git.GitRepo) -> bool:
    """Whether `rng` grew the baseline in some trailer's kinds with no commit justifying it; says so."""
    old_text = trailers.text_at(rng.split("..")[0], spec.baseline, repo)
    if not old_text:
        return False
    found = False
    for trailer, kinds in spec.admitted.items():
        def rose(a: str, b: str, kinds: Tuple[str, ...] = kinds) -> List[str]:
            return growth(spec, kinds, spec.read(a), spec.read(b), renames)
        net_grew = bool(growth(spec, kinds, spec.read(old_text), baseline, renames))  # a step's rise counts though a later step falls it
        unjustified = trailers.unjustified_rises(rng, spec.baseline, trailer, rose, repo, net_grew=net_grew,
                                                 prefix=dict(spec.trailer_prefix).get(trailer, ""))
        if unjustified:
            found = True
            print(f"THE {spec.title} BASELINE GREW in {rng} ({', '.join(kinds)}) with no `{trailer}: <why>` trailer"
                  " on the commit changing it:")
            print("\n".join(f"  - {u}" for u in unjustified))
            trailers.print_misplaced(rng, trailer, spec.baseline, repo)
    return found


def split_values(sha: str, repo: tool_git.GitRepo) -> List[str]:
    return [v for v in repo.trailer_values(sha, "Coupling") if v.startswith("split of ")]


def commit_split_refusals(spec: Spec, sha: str, values: List[str], renames: Follows, repo: tool_git.GitRepo) -> List[str]:
    """What one `split of` commit's own baseline step raised that none of its splits excuses."""
    assert spec.split_check is not None
    old, new = (spec.read(trailers.text_at(rev, spec.baseline, repo)) for rev in (f"{sha}^", sha))
    kinds = spec.trailers.get("Coupling", ())
    grown = [g for kind in kinds for g in grown_rows(spec, kind, old, new, renames)] if old else []
    return [f"{sha[:9]}: {why}" for why in spec.split_check(sha, values, grown)] if grown else []


def split_refusals(spec: Spec, rng: str, renames: Follows, repo: tool_git.GitRepo) -> List[str]:
    """`<sha9>: <why>` for every Coupling rise of a `split of` commit of `rng` its split does not excuse."""
    if spec.split_check is None or "Coupling" not in spec.trailers:
        return []
    out: List[str] = []
    for sha in repo.commits(rng, [spec.baseline], reverse=True):
        values = split_values(sha, repo)
        out += commit_split_refusals(spec, sha, values, renames, repo) if values else []
    return out


def say_split_refusals(spec: Spec, ranges: List[str], renames: Follows, repo: tool_git.GitRepo) -> bool:
    """Whether a split commit of the ranges raised what its split does not excuse; says each."""
    found = [r for rng in ranges for r in split_refusals(spec, rng, renames, repo)]
    if found:
        print(f"THE {spec.title} BASELINE GREW in a `Coupling: split of` commit past what the split credit admits:")
        print("\n".join(f"  - {r}" for r in found))
    return len(found) > 0


def unadmitted_rises(spec: Spec, ranges: List[str], baseline: Rows, renames: Follows, repo: tool_git.GitRepo) -> List[str]:
    """`<range>: <rise>` for what each pushed range raised in the baseline in an unadmitted kind: refused, trailer or not."""
    return [f"{rng}: {g}" for rng in ranges if spec.unadmitted for old_text in [trailers.text_at(rng.split("..")[0], spec.baseline, repo)]
            if old_text for g in growth(spec, spec.unadmitted, spec.read(old_text), baseline, renames)]


def say_unadmitted_rises(spec: Spec, rises: List[str]) -> bool:
    """Whether `rises` holds any; says each, with the spec's hint."""
    return say_lines(f"THE {spec.title} BASELINE GREW ({spec.baseline} only falls in {', '.join(spec.unadmitted)}; no trailer admits a rise):",
                     rises, spec.hint)


def ranges_refused(spec: Spec, ranges: List[str], baseline: Rows, renames: Follows, repo: tool_git.GitRepo) -> bool:
    """Whether a commit of the ranges grew the baseline unjustified, or past its split's credit; says each."""
    unjustified = [rng for rng in ranges if unjustified_growth(spec, rng, baseline, renames, repo)]
    return say_split_refusals(spec, ranges, renames, repo) or bool(unjustified)


def refused_falls(title: str, baseline: str, update_command: str, down: List[str]) -> bool:
    """THE FALL LOCK: whether the measure fell below `baseline` with the fall unrecorded (each said, with the command
    that records it). Every ratchet refuses it: a fall is recorded in the push making it, so the row cannot creep back."""
    if not down:
        return False
    print(frame_text.FELL_BELOW.format(title=title, baseline=baseline, rows=len(down), update_command=update_command))
    print("\n".join(f"{frame_text.ITEM}{d}" for d in down[:20]))
    if len(down) > 20:
        print(f"{frame_text.ITEM}... and {len(down) - 20} more")
    return True


def file_text(path: str, files: Files) -> Optional[str]:
    """A checked-in file's text; None when there is none (or no path is named)."""
    return files.read_text(path) if path and files.is_file(path) else None


def baseline_rows(spec: Spec, files: Files) -> Optional[Rows]:
    """The checked-in baseline's rows; None when there is none."""
    text = file_text(spec.baseline, files)
    return None if text is None else spec.read(text)


def exception_tables(spec: Spec) -> List[str]:
    """The paths of the spec's exception tables (one, or several joined by ":", as the results artifact names them); none without."""
    return [path for path in spec.exceptions.split(measured_rows.TABLE_SEPARATOR) if path]


def exception_text(spec: Spec, files: Files) -> str:
    """The spec's exception tables' text, each table's rows one after the other ("" with none)."""
    return "".join(file_text(path, files) or "" for path in exception_tables(spec))


def read_baseline(spec: Spec, files: Files) -> Optional[Rows]:
    """The checked-in baseline's rows; None, said, when there is none (a checkout that never recorded one)."""
    rows = baseline_rows(spec, files)
    if rows is None:
        print(f"{spec.tool}: no baseline {spec.baseline} -- record the measure first: {spec.update_command}", file=sys.stderr)
    return rows


def both_held(spec: Spec, files: Files) -> List[str]:
    """THE OVERLAP RULE (overlap.py): each key the baseline and the spec's exception table both hold, said; none without a table."""
    baseline_text = file_text(spec.baseline, files) or ""
    return [line for path in exception_tables(spec) for line in overlap.refusals(spec.baseline, baseline_text, path, file_text(path, files) or "")]


def say_lines(title: str, lines: List[str], hint: str) -> bool:
    """Whether `lines` holds any; says them under `title`, then the hint."""
    if lines:
        print(title)
        print("\n".join(f"{frame_text.ITEM}{v}" for v in lines))
        print(f"{frame_text.ADVICE}{hint}")
    return len(lines) > 0


def excepted_split(spec: Spec, current: Rows, table: str) -> Tuple[Rows, List[str]]:
    """(the measured rows the baseline holds, the limit refusals of the exception table's `table` text): `current` whole without one."""
    return coupling_reasons.kept_split(current, table, lambda kind, key: kind in spec.kinds and held_row(spec, kind, key) and spec.exception_owns(key))


def check(spec: Spec, measured: Rows, ranges: List[str], checkout: Checkout) -> bool:
    baseline = read_baseline(spec, checkout.files)
    if baseline is None:
        return False
    pending = pending_kinds(spec, baseline)
    removed = opted_out(spec, pending, ranges, checkout.repo)
    if pending:
        print(f"{spec.tool}: not held yet ({spec.baseline} has no limit row): {', '.join(pending)} -- `{spec.update_command}` opts them in")
        spec = without(spec, pending)
    renames = spec.follows()
    current, refused = excepted_split(spec, measured, exception_text(spec, checkout.files))
    ok = not any([
        say_lines(f"THE {spec.title} BASELINE DROPPED A KIND ({spec.baseline} held its limit row):", removed,
                  f"`{spec.update_command}` writes the limit row and the rows again."),
        say_lines(f"THE {spec.title} BASELINE AND ITS EXCEPTION TABLE OVERLAP:", both_held(spec, checkout.files),
                  f"`{spec.update_command}` leaves the key to the exception table (it never writes an excepted key to the baseline)."),
        say_lines(frame_text.GREW_PAST.format(title=spec.title, baseline=spec.baseline), violations(spec, current, baseline, renames), spec.hint),
        say_lines(frame_text.PAST_A_LIMIT.format(title=spec.title), strict_violations(spec, measured), spec.strict_hint),
        say_lines(frame_text.EXCEPTION_ROWS.format(title=spec.title, exceptions=spec.exceptions), refused, frame_text.EXCEPTION_ROWS_HINT),
        ranges_refused(spec, ranges, baseline, renames, checkout.repo),
        say_unadmitted_rises(spec, unadmitted_rises(spec, ranges, baseline, renames, checkout.repo)),
        refused_falls(spec.title, spec.baseline, spec.update_command, falls(spec, current, baseline)),
    ])
    if ok:
        held = sum(len(of_kind(spec, current, kind)) for kind in spec.kinds)
        print(frame_text.SUMMARY.format(tool=spec.tool, baseline=spec.baseline, held=held, held_rows=spec.held_rows))
    return ok


def admission_sentence(unadmitted: Tuple[str, ...], kinds: Tuple[str, ...]) -> str:
    """What the consumer's `*-unadmitted` setting says about trailers, for the header and hint `update` writes."""
    if set(kinds) <= set(unadmitted):
        return ADMITS_NOTHING
    if not unadmitted:
        return ADMITS_EVERY_KIND
    return ADMITS_SOME_KINDS.format(kinds=", ".join(unadmitted))


def baseline_text(spec: Spec, current: Rows) -> str:
    """The baseline `update` writes: the header, each kind's limit, then its held rows, sorted."""
    lines = [spec.header] + [f"limit\t{kind}\t{show(limit_of(current, kind))}" for kind in spec.kinds]
    for kind in spec.kinds:
        lines += [f"{kind}\t{key}\t{show(value)}" for key, value in sorted(of_kind(spec, current, kind).items())]
    return "\n".join(lines) + "\n"


def update(spec: Spec, current: Rows, files: Files) -> None:
    files.write_text(spec.baseline, baseline_text(spec, current))
    print(frame_text.WROTE.format(tool=spec.tool, baseline=spec.baseline))


def say_rises(tool: str, baseline: str, rises: List[str]) -> bool:
    """Whether `rises` holds any (each said: row, old value, new value). `update` records a rise like a fall, which lands
    only in a commit carrying its kind's trailer, so it exits non-zero on one: the agent sees it now, not at the push."""
    if not rises:
        return False
    print(frame_text.RISES_RECORDED.format(tool=tool, baseline=baseline, rows=len(rises)), file=sys.stderr)
    print("\n".join(f"{frame_text.ITEM}{r}" for r in rises), file=sys.stderr)
    return True


def update_saying_rises(spec: Spec, measured: Rows, files: Files) -> bool:
    """`update`, then whether the baseline it replaced took no rise (False: each said, see say_rises). The keys the spec's
    exception table holds are the table's: never written to the baseline."""
    current = excepted_split(spec, measured, exception_text(spec, files))[0]
    old = baseline_rows(spec, files)
    refused = growth(spec, spec.unadmitted, old, current, spec.follows()) if old else []
    if refused:
        print(frame_text.REFUSED_RISE.format(tool=spec.tool, kinds=", ".join(spec.unadmitted)), file=sys.stderr)
        print("\n".join(f"{frame_text.ITEM}{r}" for r in refused), file=sys.stderr)
        return False
    rises = growth(spec, spec.kinds, old, current, spec.follows()) if old else []
    update(spec, current, files)
    return not say_rises(spec.tool, spec.baseline, rises)


def vacuous(spec: Spec, current: Rows, checkout: Checkout) -> Optional[str]:
    """Why the measurement is too thin to judge or record (the registry's floors of this spec's baseline), None if it is not."""
    return floors.vacuity(spec.baseline, current, baseline_rows(spec, checkout.files) or {}, checkout.registry)


def run(spec: Spec, command: str, current_file: str, ranges: List[str], checkout: Checkout) -> int:
    """`check` (exit 1 on a violation) or `update`; 2 on an error or a vacuous measurement (could not measure: neither
    judged nor recorded)."""
    try:
        text = checkout.files.read_text(current_file)
        current = spec.read(text)
        if checkout.results is not None:
            measured_rows.record(checkout.files, checkout.results, spec.tool, spec.baseline, spec.exceptions, text)
        thin = vacuous(spec, current, checkout)
        if thin:
            print(f"{spec.tool}: could not measure: {thin}", file=sys.stderr)
            return 2
        if command == "update":
            return int(not update_saying_rises(spec, current, checkout.files))
        return 0 if check(spec, current, ranges, checkout) else 1
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"{spec.tool}: {e}", file=sys.stderr)
        return 2
