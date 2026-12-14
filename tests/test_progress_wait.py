"""The progress-aware wait: slow but moving passes where a fixed limit fails; a stall still fails within its window."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from progress_wait import wait_while_progressing  # noqa: E402


class Ticking:
    """A clock that moves only when slept on, so no test waits."""
    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def sleep(self, secs):
        self.t += secs


def fixed_limit_wait(cond, limit, c):  # the wait this replaces (tests/test_owner.py before 2026-12-14)
    t0 = c.time()
    while not cond() and c.time() - t0 < limit:
        c.sleep(0.1)
    return cond()


class ProgressWaitTest(unittest.TestCase):
    def slow_turns(self, c):
        """Each turn takes 30 s, the record changing at every turn's start and end: slow, never stalled."""
        return lambda: int(c.t // 15)

    def test_a_slow_but_progressing_turn_passes_where_the_fixed_limit_fails(self):
        c = Ticking()
        state = self.slow_turns(c)
        self.assertFalse(fixed_limit_wait(lambda: state() >= 6, 40, c), "the old wait gave up at 40 s with the turn alive")
        c = Ticking()
        state = self.slow_turns(c)
        self.assertTrue(wait_while_progressing(lambda: state() >= 6, state, 40, clock=c.time, sleep=c.sleep))

    def test_a_stalled_turn_fails_within_its_idle_window(self):
        c = Ticking()
        self.assertFalse(wait_while_progressing(lambda: False, lambda: "same", 40, clock=c.time, sleep=c.sleep))
        self.assertAlmostEqual(c.t, 40, delta=0.2)

    def test_a_turn_that_moves_forever_still_ends_at_the_cap(self):
        c = Ticking()
        self.assertFalse(wait_while_progressing(lambda: False, lambda: int(c.t), 40, cap=100, clock=c.time, sleep=c.sleep))
        self.assertAlmostEqual(c.t, 100, delta=0.2)


if __name__ == "__main__":
    unittest.main()
