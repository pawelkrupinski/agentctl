# agentctl, part `answer`: a yes / no / cannot-tell answer as a value, never a boolean that may be absent.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's only.

# THE OPTIONAL-BOOLEAN RULE (the owner, 2026-12-05; the shared ratchets library's `optional-boolean` kind): a three-state
# value is an enum whose cases say what they mean. UNKNOWN is "could not read", which a caller decides for itself; it is
# never a NO and never a YES. A truthiness test on an Answer raises, so `if answer:` cannot read UNKNOWN as either.

from enum import Enum


class Answer(Enum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "cannot tell"

    @staticmethod
    def of(known: bool) -> "Answer":
        """YES or NO for a read that succeeded."""
        return Answer.YES if known else Answer.NO

    def __bool__(self) -> bool:
        raise TypeError("an Answer is compared (`is Answer.YES`), never tested: UNKNOWN is neither yes nor no")


class CannotTell(Exception):
    """A probe could not read what it judges: no yes and no no. conditions.run_probe turns it into an UNKNOWN result
    whose detail is the message."""
