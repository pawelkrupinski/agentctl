# agentctl, part `dockercli`: the real docker binary behind the prune's port: runs one argv through the process runner, bounded
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import subprocess
from typing import Sequence
from agentctl.dockerprune import NOT_FOUND, TIMED_OUT, DockerReply
from agentctl.procrunner import ProcessRunner


class CliDockerRunner:
    """`docker` through the process runner it is handed. A missing binary and a call past the bound are replies (codes), never raised."""

    def __init__(self, runner: ProcessRunner) -> None:
        self.runner = runner

    def run(self, argv: Sequence[str], timeout: float) -> DockerReply:
        try:
            r = self.runner.run(list(argv), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except FileNotFoundError:
            return DockerReply(NOT_FOUND, "", "docker: not found")
        except subprocess.TimeoutExpired:
            return DockerReply(TIMED_OUT, "", "timed out")
        return DockerReply(r.returncode, r.stdout or "", r.stderr or "")
