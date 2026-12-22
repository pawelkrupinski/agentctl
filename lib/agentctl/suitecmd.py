# agentctl, part `suitecmd`: agentctl suite: agentctl's own test suite, run in this directory
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
import sys
from agentctl.procrunner import ProcessRunner


def cmd_suite(a: argparse.Namespace, runner: ProcessRunner) -> int:
    """`agentctl suite [tests/run.py args]`: agentctl's own test suite (tests/run.py: parallel, a timeout per test; in
    this directory). run.py takes its governor ticket itself (THE GOVERNED FAN-OUT, govpool.py: class `suite`, SUITE_CAP
    at once, charged its workers): parallel agents queue there instead of piling up. Arguments are run.py's (-j N,
    --timeout S, PATTERN...)."""
    return runner.run([sys.executable, os.path.join("tests", "run.py")] + list(a.args or []),
                                timeout=None).returncode  # the suite bounds itself (--suite-timeout)
