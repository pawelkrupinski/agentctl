# agentctl, part `fixerdispatchblock`: the fixer dispatch blocker and the claude launch mode
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
from typing import Any
from agentctl.procrunner import process_runner
from agentctl.statefile import read_record
from agentctl.fixerknobs import knob_claude, knob_claude_settings
from agentctl.core import HOME
from agentctl.paths import reds_dir


def dispatch_off() -> bool:
    """Whether the owner's DISPATCH_OFF flag file is there (`agentctl red auto off`)."""
    return os.path.exists(reds_dir("DISPATCH_OFF"))


def cached_dispatch_blocker(memo: dict[Any, Any], now: float, ttl: float = 60) -> str | None:
    """dispatch_blocker runs `claude --help`: once a minute per process is enough for a display (`memo`: Caches.status.blocker)."""
    key = (reds_dir(), dispatch_off(), knob_claude(),
           knob_claude_settings())
    hit = memo.get(key)
    if hit and now - hit[0] < ttl:
        cached: str | None = hit[1]
        return cached
    v = dispatch_blocker()
    memo[key] = (now, v)
    return v


def dispatch_blocker() -> str | None:
    """None when a headless fixer may be dispatched, else what stops it (and what the owner must run)."""
    if dispatch_off():
        return "dispatch is OFF (`~/bin/agentctl red auto on` turns it on)"
    cli = claude_cli()
    if not cli:
        return "no `claude` CLI found ($AGENTCTL_CLAUDE, PATH, ~/.local/bin/claude)"
    try:
        r = process_runner().run([cli, "--help"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"`{cli} --help` failed ({e})"
    if r.returncode != 0 or "--permission-mode" not in r.stdout or "--bg" not in r.stdout:
        return f"`{cli} --help` did not offer --bg and --permission-mode (exit {r.returncode})"
    mode = interactive_mode()
    if mode != "auto":
        return (f"interactive sessions run in permission mode {mode!r}, and a headless fixer gets no wider: it needs "
                "\"auto\". The owner enables it by setting permissions.defaultMode to \"auto\" in ~/.claude/settings.json")
    return None


def claude_cli() -> str | None:
    if knob_claude():  # set: that one only (the tests' fake)
        return knob_claude() if os.access(knob_claude(), os.X_OK) else None
    for c in (shutil_which("claude"), os.path.join(HOME, ".local", "bin", "claude")):
        if c and os.access(c, os.X_OK):
            return c
    return None


def shutil_which(name: str) -> str | None:
    import shutil
    return shutil.which(name)


def interactive_mode() -> str:
    """The permission mode interactive sessions start in (~/.claude/settings.json's permissions.defaultMode)."""
    p = knob_claude_settings() or os.path.join(HOME, ".claude", "settings.json")
    return _default_mode(read_record(p))


def _default_mode(settings: dict[str, Any] | None) -> str:
    return ((settings or {}).get("permissions") or {}).get("defaultMode") or "default"
