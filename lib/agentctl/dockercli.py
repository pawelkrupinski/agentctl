# agentctl, part `dockercli`: the real docker binary behind the prune's port: runs one argv through the process runner, bounded
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import subprocess
from typing import Sequence
from agentctl.dockerprune import NOT_FOUND, TIMED_OUT, DockerReply
from agentctl.procrunner import process_runner


class CliDockerRunner:
    """`docker` through the wired process runner. A missing binary and a call past the bound are replies (codes), never raised."""

    def run(self, argv: Sequence[str], timeout: float) -> DockerReply:
        try:
            r = process_runner().run(list(argv), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except FileNotFoundError:
            return DockerReply(NOT_FOUND, "", "docker: not found")
        except subprocess.TimeoutExpired:
            return DockerReply(TIMED_OUT, "", "timed out")
        return DockerReply(r.returncode, r.stdout or "", r.stderr or "")
