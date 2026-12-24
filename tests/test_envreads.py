"""THE ENVIRONMENT AND WALL LEAVES (knobread, clock): the reads deciders spelled inline as os.environ / time calls. A variable SET
to '' is told apart from an unset one (env_value, env_optional); $CLAUDE_PID is a number or None; the wall's sleep and monotonic
reads are the process's real ones, not the injected Clock's."""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401  (the hermetic harness before any agentctl import)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
from agentctl.clock import wall_monotonic, wall_sleep  # noqa: E402
from agentctl.knobread import claude_pid_env, env_optional, env_value  # noqa: E402


class EnvReadsTest(unittest.TestCase):
    def test_env_value_keeps_a_variable_set_to_empty_and_defaults_an_unset_one(self):
        with mock.patch.dict(os.environ, {"AGENTCTL_TEST_X": ""}):
            self.assertEqual(env_value("AGENTCTL_TEST_X", "dflt"), "")
        with mock.patch.dict(os.environ):
            os.environ.pop("AGENTCTL_TEST_X", None)
            self.assertEqual(env_value("AGENTCTL_TEST_X", "dflt"), "dflt")

    def test_env_optional_is_none_only_when_unset(self):
        with mock.patch.dict(os.environ, {"AGENTCTL_TEST_X": ""}):
            self.assertEqual(env_optional("AGENTCTL_TEST_X"), "")
        with mock.patch.dict(os.environ):
            os.environ.pop("AGENTCTL_TEST_X", None)
            self.assertIsNone(env_optional("AGENTCTL_TEST_X"))

    def test_claude_pid_is_a_number_or_none(self):
        for value, want in (("4242", 4242), ("", None), ("abc", None), ("-1", None)):
            with mock.patch.dict(os.environ, {"CLAUDE_PID": value}):
                self.assertEqual(claude_pid_env(), want, value)
        with mock.patch.dict(os.environ):
            os.environ.pop("CLAUDE_PID", None)
            self.assertIsNone(claude_pid_env())


class WallLeavesTest(unittest.TestCase):
    def test_wall_sleep_sleeps_the_processs_real_time(self):
        with mock.patch("time.sleep") as slept:
            wall_sleep(0.25)
        slept.assert_called_once_with(0.25)

    def test_wall_monotonic_reads_the_monotonic_wall(self):
        with mock.patch("time.monotonic", return_value=12.5):
            self.assertEqual(wall_monotonic(), 12.5)


if __name__ == "__main__":
    unittest.main()
