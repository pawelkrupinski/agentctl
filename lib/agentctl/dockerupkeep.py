# agentctl, part `dockerupkeep`: the upkeep's Docker step: the knob read, the images pruned, said in one line
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Callable
from agentctl.dockercli import CliDockerRunner
from agentctl.dockerprune import DockerRunner, prune_docker_images
from agentctl.procrunner import ProcessRunner
from agentctl.govknobs import knob_docker_image_prune_days


DockerFactory = Callable[[ProcessRunner], DockerRunner]  # what the upkeep is handed to reach docker, given its process runner: the real command line, or a test's fake


def cli_docker(runner: ProcessRunner) -> DockerRunner:
    return CliDockerRunner(runner)


def docker_upkeep_line(open_docker: DockerFactory, runner: ProcessRunner) -> str:
    """The upkeep's step: docker opened, its unused images pruned to the configured age, its line."""
    return prune_docker_images(open_docker(runner), knob_docker_image_prune_days())
