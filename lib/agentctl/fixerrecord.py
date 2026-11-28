# agentctl, part `fixerrecord`: the dispatched fixer's record file (`fixer.json`): read once, saved after each change
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statefile import read_record, write_json
from typing import Any


class FixerRecord:
    """The record a fixer's wrapper and its session share on disk: `rec` is the dict, `save()` writes it, `note()` reads
    the note the session left in the file since."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.rec: Any = read_record(path)

    def save(self) -> None:
        write_json(self.path, self.rec)

    def note(self) -> Any:
        return (read_record(self.path) or {}).get("note")
