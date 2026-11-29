# agentctl, part `redcrashoutcome`: the outcomes of a fixer's ended turn that count as a crash and the neutral ones
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re


RED_CRASH_OUTCOME = re.compile(r"(NOT STARTED|ended with no|exit -?\d+ with no|TIMED OUT|lease expired|"
                               r"STOPPED: the red's lease was lost|STALLED|ORPHANED|store auth failed)")


RED_CRASH_NEUTRAL = re.compile(r"(RELEASED|STOPPED: the fixer's wrapper was stopped|LIMITED: )")


