"""THE DATA LINES OF A TAB-SEPARATED TABLE: every table of the library (baselines, exception tables, registries, rule tables) skips the
same lines, the `#` comments and the blank ones, and the engines that report a problem name the line by its number in the file."""
from __future__ import annotations

from typing import List, Tuple


def data_lines(text: str) -> List[Tuple[int, str]]:
    """Each data line of `text` with its 1-based number in the file (comment and blank lines skipped, so their numbers are not used)."""
    return [(number, line) for number, line in enumerate(text.splitlines(), 1) if line.strip() and not line.startswith("#")]


def data_cells(text: str) -> List[List[str]]:
    """The tab-split cells of each data line of `text`."""
    return [line.split("\t") for _, line in data_lines(text)]
