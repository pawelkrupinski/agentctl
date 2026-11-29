# agentctl, part `gitenv`: the environment a git or a tool of agentctl's runs in: for an unattended fetch, and without the caller's GIT_ variables
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.core import GIT_NET_SSH


def unattended_fetch_env() -> dict[str, str]:
    """The environment of a fetch nobody watches: never prompting, ssh keepalives on."""
    return dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_SSH_COMMAND=GIT_NET_SSH)


def without_git_variables() -> dict[str, str]:
    """The caller's environment without its GIT_ variables (a tool run in another worktree must not inherit its repo)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
