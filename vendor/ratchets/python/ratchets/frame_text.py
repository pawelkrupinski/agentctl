"""WHAT A GATE SAYS AROUND ITS ROWS: the frame lines of baseline_ratchet.check and of its `update`, one template each, printed
by the engine and read back by parity.py. A gate's rows are the `  - <row>` items; the frame is the summary it says when it holds, the header over
each block of items and the advice under the block. A frame line names no `kind key`, so parity explains one only through the
keyed items of the same gate (parity.framed_lines); this module only says whether a line is a gate's summary, header or advice.
The advice is read where it stands (the line closing one of the gate's blocks): the exception-rows advice is every gate's.

The parts a consumer's registry or the run fills (a baseline path, a table path, a count; a hint's `@NAME@`, such as the
admission sentence, one of the texts the gate may put there) are left open in the pattern; the rest (title, tool, held-rows
words, update command, the hint's text) is the gate's own, as its `spec_for` says it (gate_frames.py)."""
from __future__ import annotations

import dataclasses
import re
import string
from typing import Mapping, Pattern, Sequence, Tuple

SUMMARY = "{tool}: within {baseline} ({held} {held_rows})"
GREW_PAST = "{title} GREW past {baseline}:"
PAST_A_LIMIT = "{title} PAST A LIMIT where no row is admitted:"
EXCEPTION_ROWS = "THE {title} EXCEPTION ROWS ({exceptions}) do not hold:"
EXCEPTION_ROWS_HINT = ("A kept key stays at its row's limit: a fall lowers it, a key within its rule strikes its row, a rise is cut"
                       " back or the limit raised (a row loosened, under its kind's trailer).")
FELL_BELOW = ("{title} FELL BELOW {baseline}, UNRECORDED ({rows} rows): lock the fall in -- run `{update_command}`"
              " and commit the baseline with the change (a fall needs no trailer):")
# the headers over a block of measured rows: what a measure change can flip (the overlap and trailer headers judge the
# checked-in tables and the commits, not the measure, so a release cannot flip them and they stay unexplained)
ROW_HEADERS = (GREW_PAST, PAST_A_LIMIT, EXCEPTION_ROWS, FELL_BELOW)
# what `update` says: the line it says when it wrote the baseline (its summary), and the headers over the rises it refused to
# record or recorded (exit 1 both): what a measure change can make the library's update say where the consumer's did not
WROTE = "{tool}: wrote {baseline} -- a rise is committed with its kind's trailer"
REFUSED_RISE = ("{tool}: refusing to record a rise -- no trailer admits one of {kinds}; cut the code back"
                " (or keep it as a dated row of its exception table):")
RISES_RECORDED = ("{tool}: RISES RECORDED IN {baseline} ({rows}) -- each needs its kind's trailer in the commit's final block,"
                  " or cut the code back and run update again:")
UPDATE_HEADERS = (REFUSED_RISE, RISES_RECORDED)
ITEM = "  - "  # how say_lines and refused_falls print each row under a header
ADVICE = "  "  # how say_lines prints the hint under the rows
# filled by the registry or the run: a path, a count, a list of kinds
OPEN = {"baseline": r"\S+", "exceptions": r"\S+", "held": r"\d+", "rows": r"\d+", "kinds": r"[\w-]+(?:, [\w-]+)*"}
HINT_PART = re.compile(r"@([A-Z]+)@")  # a part of a hint the registry fills (`@ADMISSION@`, `@KEPT@`, `@FAMILIES@`)


@dataclasses.dataclass(frozen=True)
class Frame:
    """One gate's frame lines, as patterns a whole line must match."""
    title: str
    headers: Tuple[Pattern[str], ...]
    summary: Pattern[str]
    advice: Tuple[Pattern[str], ...]

    def heads(self, line: str) -> bool:
        """Whether the line is one of this gate's block headers (the items under it are this gate's rows)."""
        return any(p.fullmatch(line) for p in self.headers)

    def sums(self, line: str) -> bool:
        """Whether the line is this gate's summary (it held, or its update wrote the baseline)."""
        return self.summary.fullmatch(line) is not None

    def advises(self, line: str) -> bool:
        """Whether the line is one of this gate's advice lines (only the gate's where it closes the gate's block)."""
        return any(p.fullmatch(line) for p in self.advice)


def frame(title: str, tool: str, held_rows: str, update_command: str, hints: Sequence[str],
          fillers: Mapping[str, Sequence[str]]) -> Frame:
    """The frame of the gate whose spec says these words; `hints` are its hint templates, each `@NAME@` part one of the
    patterns `fillers[NAME]` (what the gate's `spec_for` may put there)."""
    fields = {"title": title, "tool": tool, "held_rows": held_rows, "update_command": update_command}
    advice = tuple(re.compile(re.escape(ADVICE) + hint_pattern(h, fillers)) for h in (*hints, EXCEPTION_ROWS_HINT))
    summary = re.compile("|".join(f"(?:{pattern(t, fields).pattern})" for t in (SUMMARY, WROTE)))
    return Frame(title, tuple(pattern(t, fields) for t in (*ROW_HEADERS, *UPDATE_HEADERS)), summary, advice)


def pattern(template: str, fields: Mapping[str, str]) -> Pattern[str]:
    """A template as a pattern: its text and the gate's `fields` literal, the OPEN parts as theirs."""
    parts = [re.escape(text) + field_pattern(name or "", fields) for text, name, _format, _conversion in string.Formatter().parse(template)]
    return re.compile("".join(parts))


def field_pattern(name: str, fields: Mapping[str, str]) -> str:
    """A template field's pattern: the gate's own value literal, an OPEN part as its pattern, no field ("") nothing."""
    if not name:
        return ""
    return re.escape(fields[name]) if name in fields else OPEN[name]


def hint_pattern(template: str, fillers: Mapping[str, Sequence[str]]) -> str:
    """A hint template's text literal, each `@NAME@` part one of its fillers (KeyError: a part the gate never fills)."""
    parts = HINT_PART.split(template)  # text, name, text, name, ..., text
    return "".join(re.escape(part) if i % 2 == 0 else f"(?:{'|'.join(fillers[part])})" for i, part in enumerate(parts))
