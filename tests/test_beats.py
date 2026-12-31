"""The beat files: a loop's last sign of life and its age."""
import gc, os, sys, unittest, warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class BeatAgeTest(unittest.TestCase):
    def test_a_written_beat_has_an_age_and_a_missing_one_none(self):
        A.write_beat("beats-test")
        self.assertIsNotNone(A.beat_age("beats-test"))
        self.assertIsNone(A.beat_age("beats-never-written"))

    def test_reading_the_age_leaves_no_file_open(self):
        A.write_beat("beats-test")
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            A.beat_age("beats-test")
            gc.collect()
        # the beat's own file: gc.collect() also finalizes what ANOTHER test of this worker left open (a socket, 2026-11-28)
        self.assertEqual([w for w in seen if issubclass(w.category, ResourceWarning) and "beats-test" in str(w.message)], [])


class BeatThrottleTest(unittest.TestCase):
    """2026-12-31: the processor wrote processor.beat ~150 times a minute (every step of every 5 s round); fseventsd logged each."""

    def test_the_bound_is_a_sixth_of_the_limit_and_at_least_five_seconds(self):
        self.assertEqual(A.beat_bound(300), 50)
        self.assertEqual(A.beat_bound(12), 5)

    def test_a_beat_is_due_when_never_written_stale_or_the_clock_went_back(self):
        self.assertTrue(A.beat_due(None, 100, 50))
        self.assertFalse(A.beat_due(100, 149.9, 50))
        self.assertTrue(A.beat_due(100, 150, 50))
        self.assertTrue(A.beat_due(100, 90, 50))

    def test_many_steps_within_the_bound_write_the_beat_once(self):
        from unittest import mock
        import importlib
        loop_part = importlib.import_module("agentctl.processorloop")
        now, writes = [1000.0], []
        clock = type("C", (), {"time": lambda self: now[0]})()
        loop = loop_part.ProcessorLoop("R", "D", clock, None, None, None, [("a", 1), ("b", 2)], "server", True, [], {}, {}, {},
                                       lambda *a: None, inbox=None)
        with mock.patch.object(loop_part, "write_beat", writes.append), mock.patch.object(loop_part, "sd_notify"), \
                mock.patch.object(loop_part, "restart_if_changed"), \
                mock.patch.object(loop_part, "run_step", lambda *a: loop_part.StepOutcome.DONE):
            for _ in range(10):  # ten rounds of two steps, 1 s apart: 30 beats before the throttle
                loop.run_steps()
                now[0] += 1
            self.assertEqual(writes, ["processor"])
            now[0] += loop.beat_bound
            loop.run_steps()
            self.assertEqual(writes, ["processor", "processor"])

if __name__ == "__main__":
    unittest.main()
