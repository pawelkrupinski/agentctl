# agentctl, part `knobread`: the knob readers: a number or a text from the environment (the config file's values are put there), else the default
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os


def env_number(name: str, default: float) -> float:
    try:
        return float(os.environ[name]) if os.environ.get(name) else default
    except ValueError:
        return default


def env_text(name: str, default: str = "") -> str:
    """A knob's text: the environment's (or the config file's) when set and not empty, else the default."""
    return os.environ.get(name) or default


def environment_of() -> dict[str, str]:
    """The environment as it is now, read once: a copy a decision looks names up in (a knob SET to '' is set)."""
    return dict(os.environ)


def env_value(name: str, default: str) -> str:
    """The variable exactly as the environment has it (a variable SET to '' is '', not the default)."""
    return os.environ.get(name, default)


def env_optional(name: str) -> str | None:
    """The variable exactly as the environment has it, None when unset."""
    return os.environ.get(name)


def claude_pid_env() -> int | None:
    """$CLAUDE_PID as a number, or None when unset or not one."""
    pid = env_text("CLAUDE_PID")
    return int(pid) if pid.isdigit() else None
