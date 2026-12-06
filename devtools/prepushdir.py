#!/usr/bin/env python3
"""devtools/prepushdir.py <tmp>: print the directory hooks/pre-push builds its checkout under (lib/agentctl/prepushdir.py).

$AGENTCTL_PREPUSH_DIR when set, else /Volumes/kinowo-cache/agentctl-prepush when that volume is mounted and writable
(FSEvents logging is off there), else <tmp> (the hook passes its $TMPDIR). The hook creates the directory."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
from agentctl.govknobs import knob_prepush_dir  # noqa: E402
from agentctl.prepushdir import prepush_base  # noqa: E402
from agentctl.prepushsweep import volume_facts  # noqa: E402


def main(argv: list[str]) -> int:
    print(prepush_base(knob_prepush_dir(), *volume_facts(), argv[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
