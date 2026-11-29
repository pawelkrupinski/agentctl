# agentctl, part `redblockcauses`: the causes a red's block is recorded under: a crash loop, the owner's decision, an agentctl defect
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.



CRASH_LOOP_CAUSE = "fixer-crash-loop"


# 24 h -- each lapse re-offered the red to fixers who could not decide it, and the RED ESCALATE / GAVE UP entries
# piled up; the owner is reminded instead (ask.py), and the block's probe still clears it)
DECISION_CAUSE = "owner-decision"


AGENTCTL_DEFECT_CAUSE = "agentctl-defect"
