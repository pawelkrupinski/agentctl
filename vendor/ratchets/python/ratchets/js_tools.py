"""THE JS/TS TOOLCHAIN of the js_quality gate: node, and the library's pinned node package (`node/js-quality/`: ESLint,
sonarjs, jscpd, dependency-cruiser) installed ONCE per lock OUTSIDE the consumer's checkout -- `$RATCHETS_TOOL_CACHE`, else
`$XDG_CACHE_HOME/ratchets`, else `~/.cache/ratchets`, in `js-quality/<lock hash>` -- and shared by every worktree: a
node_modules left in a tree is read by the next `grep -r`. The install is built beside its place and renamed into it, so two
installs at once each finish and one rename wins. The leaf: it reads the environment and starts node and npm."""
from __future__ import annotations

import hashlib
import os
import sys
from dataclasses import dataclass
from typing import List, Mapping

from ratchets import tool_process
from ratchets.seams.tool_files import Files

SOURCES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "node", "js-quality")
MANIFESTS = ("package.json", "package-lock.json")
LIST_TOOLS = "report.js"


@dataclass(frozen=True)
class Probe:
    """What the machine has: node, npm, the installed tools."""
    node: bool
    npm: bool
    tools: bool


def installs(probe: Probe, installed: str) -> List[str]:
    """Where to install the tools: `installed` when they are absent and node and npm can (RuntimeError when they cannot)."""
    refusal(Probe(probe.node, probe.npm or probe.tools, True), installed)
    return [] if probe.tools else [installed]


def refusal(probe: Probe, installed: str) -> None:
    """RuntimeError saying what is missing: node, npm (needed once, to install) or the tools themselves."""
    missing = {"node": not probe.node, "npm": not probe.npm, str(installed): not probe.tools}
    reasons = {"node": "node is not installed", "npm": "npm is not installed (needed once, to install the tools)",
               str(installed): f"the tools did not install in {installed}"}
    problems = [reasons[name] for name, absent in missing.items() if absent]
    raise_for(problems)


def raise_for(problems: List[str]) -> None:
    if problems:
        raise RuntimeError("js quality: " + "; ".join(problems))


def failed_install(code: int, build: str) -> None:
    raise_for([f"npm ci failed in {build}"] * int(code != 0))


class Toolchain:
    """node and the pinned tools, over the files and processes handed in (a test hands in fakes)."""

    def __init__(self, files: Files, runner: tool_process.Runner, env: Mapping[str, str], sources: str = SOURCES) -> None:
        self.files, self.runner, self.env, self.sources = files, runner, env, sources

    @classmethod
    def here(cls) -> "Toolchain":
        return cls(Files.here(), tool_process.SubprocessRunner(), tool_process.environment())

    def report_script(self) -> str:
        return os.path.join(self.sources, LIST_TOOLS)

    def lock_key(self) -> str:
        """The first 16 digits of `cat package.json package-lock.json | git hash-object --stdin`: a bump installs beside the old set."""
        data = b"".join(self.files.read_bytes(os.path.join(self.sources, name)) for name in MANIFESTS)
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()[:16]

    def cache_root(self) -> str:
        return self.env.get("RATCHETS_TOOL_CACHE") or os.path.join(
            self.env.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "ratchets")

    def installed_dir(self) -> str:
        return os.path.join(self.cache_root(), "js-quality", self.lock_key())

    def has_eslint(self, installed: str) -> bool:
        return self.files.is_file(os.path.join(installed, "node_modules", ".bin", "eslint"))

    def ensure(self) -> str:
        """The directory whose node_modules holds the pinned tools, installed when absent; RuntimeError when node or npm is
        missing or the install fails."""
        installed = self.installed_dir()
        probe = Probe(self.tool_present("node"), self.tool_present("npm"), self.has_eslint(installed))
        for target in installs(probe, installed):
            self.install(target)
        self.require(installed)
        return installed

    def tool_present(self, name: str) -> bool:
        return self.runner.capture(tool_process.Command([name, "--version"], self.env)).code == 0

    def require(self, installed: str) -> None:
        """RuntimeError unless the pinned tools are there."""
        refusal(Probe(True, True, self.has_eslint(installed)), installed)

    def install(self, installed: str) -> None:
        print(f"js quality: installing the tools (npm ci in {installed})", file=sys.stderr)
        build = self.files.new_directory(os.path.dirname(installed), os.path.basename(installed) + ".build.")
        try:
            self.build_into(build)
            self.files.rename(build, installed)  # False: another install won the rename
        finally:
            self.files.remove_tree(build)

    def build_into(self, build: str) -> None:
        for name in MANIFESTS:
            self.files.copy_file(os.path.join(self.sources, name), os.path.join(build, name))
        done = self.runner.capture(tool_process.Command(["npm", "ci", "--no-audit", "--no-fund", "--silent"], self.env,
                                                        cwd=build, stderr_through=True))
        failed_install(done.code, build)

    def node_env(self, installed: str) -> Mapping[str, str]:
        """The report finds the tools here: its binaries by JS_QUALITY_NODE_MODULES, its require()s by NODE_PATH."""
        modules = os.path.join(installed, "node_modules")
        node_path = self.env.get("NODE_PATH")
        return {**self.env, "JS_QUALITY_NODE_MODULES": modules, "NODE_PATH": modules + (":" + node_path if node_path else "")}

    def run_node(self, installed: str, arguments: List[str], cwd: str) -> int:
        """`node <report script> <arguments>` in `cwd`: its stdout dropped, its stderr this process's; the exit status."""
        return self.run_script(installed, self.report_script(), arguments, cwd)

    def run_script(self, installed: str, script: str, arguments: List[str], cwd: str) -> int:
        """`node <script> <arguments>` in `cwd` with the installed tools found: its stdout dropped, its stderr this process's;
        the exit status."""
        argv = ["node", script, *arguments]
        return self.runner.capture(tool_process.Command(argv, self.node_env(installed), cwd=cwd, stderr_through=True)).code

    def script(self, name: str) -> str:
        """The path of one of the library's node scripts (`family_facts.js`)."""
        return os.path.join(self.sources, name)

    def run_shell(self, command: str, cwd: str) -> tool_process.Captured:
        """A consumer's `extra-rows` command (`sh -c`) in `cwd`: stdout captured, stderr this process's."""
        return self.runner.capture(tool_process.Command(["sh", "-c", command], self.env, cwd=cwd, stderr_through=True))
