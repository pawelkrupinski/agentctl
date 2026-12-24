"""The Docker image prune of the upkeep (2026-12-15: images grew unbounded, 23 GB pruned by hand): the pure decision, the
port's fake, the CLI adapter's mapping of a missing binary and a timeout, and the upkeep's wiring. Images only, never volumes."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (the harness: HOME, PATH, git config; puts lib on the path)
from fake_runner import FakeRunner  # noqa: E402
from agentctl.dockercli import CliDockerRunner  # noqa: E402
from agentctl.dockerprune import DOCKER_TIMEOUT, DockerReply, FakeDockerRunner, prune_argv, prune_docker_images  # noqa: E402
from agentctl.dockerupkeep import docker_upkeep_line  # noqa: E402

SAYS_FREED = DockerReply(0, "Deleted Images:\nuntagged: x\n\nTotal reclaimed space: 23.4GB\n", "")


class PruneArgvTest(unittest.TestCase):
    def test_the_default_is_seven_days_of_images_and_nothing_else(self):
        self.assertEqual(prune_argv(7), ("docker", "image", "prune", "-a", "-f", "--filter", "until=168h"))

    def test_the_filter_follows_the_knob(self):
        self.assertEqual(prune_argv(1)[-1], "until=24h")
        self.assertEqual(prune_argv(0.5)[-1], "until=12h")

    def test_zero_or_less_is_off_never_a_prune_of_everything(self):
        self.assertIsNone(prune_argv(0))
        self.assertIsNone(prune_argv(-3))

    def test_the_argv_never_names_volumes_or_a_system_prune(self):
        for days in (0.1, 1, 7, 365):
            argv = prune_argv(days)
            assert argv is not None
            self.assertNotIn("volume", argv)
            self.assertNotIn("system", argv)
            self.assertNotIn("--volumes", argv)
            self.assertEqual(argv[:3], ("docker", "image", "prune"))


class PruneLineTest(unittest.TestCase):
    def test_it_runs_the_one_command_bounded_and_says_the_space_freed(self):
        runner = FakeDockerRunner(SAYS_FREED)
        self.assertEqual(prune_docker_images(runner, 7), "docker: pruned images unused for 7 days, 23.4GB freed")
        self.assertEqual(runner.calls, [prune_argv(7)])
        self.assertEqual(runner.timeouts, [DOCKER_TIMEOUT])

    def test_a_prune_that_finds_nothing_says_zero(self):
        self.assertEqual(prune_docker_images(FakeDockerRunner(DockerReply(0, "Total reclaimed space: 0B\n", "")), 7),
                         "docker: pruned images unused for 7 days, 0B freed")

    def test_off_runs_nothing(self):
        runner = FakeDockerRunner(SAYS_FREED)
        self.assertEqual(prune_docker_images(runner, 0), "docker: image prune off")
        self.assertEqual(runner.calls, [])

    def test_no_docker_binary_and_no_daemon_skip_quietly(self):
        for reply in (DockerReply(127, "", "docker: not found"),
                      DockerReply(1, "", "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"),
                      DockerReply(1, "", "failed to connect to the docker API at unix:///Users/p/.docker/run/docker.sock")):
            self.assertEqual(prune_docker_images(FakeDockerRunner(reply), 7), "docker: not running, skipped")

    def test_a_real_failure_and_a_timeout_are_said_not_skipped(self):
        failed = prune_docker_images(FakeDockerRunner(DockerReply(1, "", "boom")), 7)
        self.assertEqual(failed, "docker: image prune failed (exit 1: boom)")
        self.assertIn("timed out", prune_docker_images(FakeDockerRunner(DockerReply(124, "", "timed out")), 7))


class CliAdapterTest(unittest.TestCase):
    def tearDown(self):
        A.wire_runner(A.ProcessRunner())

    def test_it_passes_the_argv_and_the_bound_to_the_process_runner(self):
        seen = []
        A.wire_runner(FakeRunner(run=lambda argv, **k: seen.append((argv, k["timeout"])) or subprocess.CompletedProcess(argv, 0, "ok", "")))
        self.assertEqual(CliDockerRunner(A.process_runner()).run(["docker", "x"], 9), DockerReply(0, "ok", ""))
        self.assertEqual(seen, [(["docker", "x"], 9)])

    def test_a_missing_binary_and_a_timeout_become_replies(self):
        def missing(argv, **k):
            raise FileNotFoundError("docker")

        def slow(argv, **k):
            raise subprocess.TimeoutExpired(argv, 1)
        A.wire_runner(FakeRunner(run=missing))
        self.assertEqual(CliDockerRunner(A.process_runner()).run(["docker"], 1).returncode, 127)
        A.wire_runner(FakeRunner(run=slow))
        self.assertEqual(CliDockerRunner(A.process_runner()).run(["docker"], 1).returncode, 124)


class UpkeepWiringTest(unittest.TestCase):
    def test_the_upkeep_line_uses_the_knob(self):
        os.environ["AGENTCTL_DOCKER_IMAGE_PRUNE_DAYS"] = "3"
        self.addCleanup(os.environ.pop, "AGENTCTL_DOCKER_IMAGE_PRUNE_DAYS", None)
        runner = FakeDockerRunner(SAYS_FREED)
        self.assertEqual(docker_upkeep_line(lambda _runner: runner, A.process_runner()), "docker: pruned images unused for 3 days, 23.4GB freed")
        self.assertEqual(runner.calls[0][-1], "until=72h")

    def test_run_upkeep_prunes_through_the_docker_it_is_given_and_logs_the_line(self):
        A.wire_runner(FakeRunner(run=lambda argv, **k: subprocess.CompletedProcess(argv, 0, "", "")))
        docker = FakeDockerRunner(DockerReply(1, "", "Cannot connect to the Docker daemon"))
        saved = A.fixer_records, A.red_active
        A.fixer_records, A.red_active = (lambda: []), (lambda st: {})
        try:
            lines = A.run_upkeep(A.CurrentStore(A.process_store, A.epoch_now), sbt_cache=lambda: [A.InMemorySbtCacheFiles("/c/v2", {})], docker=lambda _runner: docker)
        finally:
            A.fixer_records, A.red_active = saved
            A.wire_runner(A.ProcessRunner())
        self.assertIn("docker: not running, skipped", lines)
        self.assertEqual(len(docker.calls), 1)


if __name__ == "__main__":
    unittest.main()
