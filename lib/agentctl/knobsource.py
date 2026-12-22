# agentctl, part `knobsource`: THE LEAF `agentctl config` reads and writes files through: agentctl's own code and AGENTCTL.md
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files): config decides what the knobs are, this module touches the disk.

import os
from agentctl.selfcode import TOOL_PATH, code_files
from agentctl.statefile import note_failure


def config_source_text() -> list[tuple[str, str]]:
    """All of agentctl's code (the entry and its parts), one text per file: (relative path, text)."""
    out = []
    for rel, p in code_files(TOOL_PATH):
        try:
            with open(p) as f:
                out.append((rel, f.read()))
        except FileNotFoundError:
            pass
        except OSError as e:
            note_failure("source unreadable", e)
    return out


def file_text(path: str) -> str:
    """The text of the file at path; OSError when it cannot be read."""
    with open(path) as f:
        return f.read()


def replace_file_text(path: str, text: str) -> None:
    """Write text over the file at path."""
    with open(path, "w") as f:
        f.write(text)


def path_exists(path: str) -> bool:
    """Whether anything is at path."""
    return os.path.exists(path)
