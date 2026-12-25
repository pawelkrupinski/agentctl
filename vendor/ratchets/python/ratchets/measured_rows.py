"""THE MEASURED ROWS A GATE RECORDS for the results artifact (results.py): when the gate's run is handed a results directory
(`RATCHETS_RESULTS_DIR`, read once by gate_run's composition root into the checkout), every baseline gate writes the rows it just
measured -- the very rows it judges, not a second measure (the design gate's also the keys its exemptions table keeps, which
its engine never sees: design_check.record_measured) -- to `<dir>/<its baseline's path>`, headed by one comment line naming the gate:

  # ratchets-rows<TAB>1<TAB>gate=<tool><TAB>baseline=<path><TAB>exceptions=<path or empty>
  <kind><TAB><key><TAB><value>      the measure's rows (`limit` rows, `scanned` rows included), as the engine read them

A `#` line is a comment to the row parser, so the file is an ordinary rows file too (a JVM export written by sbt is one without
the header, handed to results.py by name)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List, Optional

from ratchets.seams.tool_files import Files

MAGIC = "# ratchets-rows"
FORMAT = "1"
ENVIRONMENT = "RATCHETS_RESULTS_DIR"


@dataclass(frozen=True)
class Recorded:
    gate: str
    baseline: str
    exceptions: str
    path: str        # the recorded file


TABLE_SEPARATOR = ":"   # between exception tables in `exceptions=`; shell-friendly, not a comma or `=` of the --gate spec, and no path of ours holds one


def header(gate: str, baseline: str, exceptions: str) -> str:
    return f"{MAGIC}\t{FORMAT}\tgate={gate}\tbaseline={baseline}\texceptions={exceptions}\n"


def record(files: Files, directory: str, gate: str, baseline: str, exceptions: str, rows_text: str) -> str:
    """Writes the rows under the directory at the baseline's path; returns the file written."""
    path = os.path.join(directory, baseline)
    files.write_text(path, header(gate, baseline, exceptions) + rows_text)
    return path


def parse_header(line: str) -> Optional[Dict[str, str]]:
    """The header's fields, None when the line is no header of this format."""
    cells = line.rstrip("\n").split("\t")
    if len(cells) < 2 or cells[0] != MAGIC or cells[1] != FORMAT:
        return None
    return dict(cell.split("=", 1) for cell in cells[2:] if "=" in cell)


def recorded_file(files: Files, path: str) -> Optional[Recorded]:
    first = next(iter(files.read_text(path).splitlines()), "")
    fields = parse_header(first)
    if fields is None or not fields.get("baseline"):
        return None
    return Recorded(fields.get("gate", ""), fields["baseline"], fields.get("exceptions", ""), path)


def recorded(files: Files, directory: str) -> List[Recorded]:
    """Every recorded rows file under the directory (a file without the header is left out), sorted by baseline."""
    found: List[Recorded] = []
    for path in files.under(directory):
        entry = recorded_file(files, path)
        if entry is not None:
            found.append(entry)
    return sorted(found, key=lambda entry: entry.baseline)
