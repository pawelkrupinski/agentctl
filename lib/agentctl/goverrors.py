# agentctl, part `goverrors`: the governor's refusal: GovTimeout, raised by its wait (govwait) and caught by the checks that waited for a slot
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.


class GovTimeout(RuntimeError):
    """The governor did not admit the work within its bound (audit #12: an unbounded wait hid a stuck queue entry)."""
