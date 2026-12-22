# agentctl, part `maintfiles`: THE LEAF the orphan and Spotlight passes touch the machine through: owner record files, marker files, SIGTERM
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files, process): maint.py decides, this module touches the disk and the processes.

import os
import signal


def unlink_quiet(path: str) -> None:
    """Remove the file at path; a file already gone is no error."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def dir_exists(path: str | None) -> bool:
    return bool(path) and os.path.isdir(str(path))


def lacks_marker(directory: str, marker: str) -> bool:
    """directory exists without its marker file."""
    return os.path.isdir(directory) and not os.path.exists(os.path.join(directory, marker))


def touch(path: str) -> bool:
    """Create path when it is not there; False when that cannot be done."""
    try:
        open(path, "a").close()
    except OSError:
        return False
    return True


def exclude_addition(have: str, marker: str) -> str | None:
    """What to append to an exclude file holding `have` so that it lists marker (a line of its own); None when it does."""
    if marker in have.split():
        return None
    return ("" if not have or have.endswith("\n") else "\n") + marker + "\n"


def read_if_present(path: str) -> str:
    """The text of the file at path, '' when there is none."""
    if not os.path.exists(path):
        return ""
    with open(path) as f:
        return f.read()


def exclude_marker(excl: str, marker: str) -> bool:
    """marker listed in the exclude file at excl (made when it is missing); False when that cannot be done."""
    try:
        have = read_if_present(excl)
        addition = exclude_addition(have, marker)
        if addition is not None:
            os.makedirs(os.path.dirname(excl), exist_ok=True)
            with open(excl, "a") as f:
                f.write(addition)
    except OSError:
        return False
    return True


def terminate(pid: object) -> bool:
    """SIGTERM to pid; False when there is no such process."""
    try:
        os.kill(int(str(pid)), signal.SIGTERM)
    except ProcessLookupError:
        return False
    return True
