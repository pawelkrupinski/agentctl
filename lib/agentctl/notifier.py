# agentctl, part `notifier`: THE DESKTOP NOTIFIER: one notification through terminal-notifier or osascript, each channel bounded, and why the last reached nobody
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from typing import Iterable
from agentctl.procrunner import process_runner
from agentctl.core import HOME
from agentctl.watchknobs import knob_notify_timeout
from agentctl.watchknobs import knob_notifier, knob_notify


def applescript_string(text: object) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def notifier_bin():
    """terminal-notifier (clickable), from $AGENTCTL_NOTIFIER, PATH or the nix profile; None when absent."""
    import shutil
    return knob_notifier() or shutil.which("terminal-notifier") \
        or next((p for p in (f"{HOME}/.nix-profile/bin/terminal-notifier",) if os.path.exists(p)), None)


def notifier_argv(tn: str, title: str, text: str, url: str | None = None, group: str | None = None) -> list[str]:
    """terminal-notifier's argv: a click runs `open -a 'Google Chrome' URL` (Chrome forced); -group replaces the older
    notification of the same item instead of stacking."""
    argv = [tn, "-title", title, "-message", text, "-sound", "Basso"]
    if group:
        argv += ["-group", str(group)]
    if url:
        argv += ["-execute", f"open -a 'Google Chrome' {shlex.quote(url)}"]
    return argv


NOTIFY_FIX_TIMEOUT = ("{ch} timed out: the laptop was overloaded (`agentctl gov status`, `uptime`); the notifier tries "
                      "again next pass")


NOTIFY_FIX = {"terminal-notifier": "allow terminal-notifier in System Settings > Notifications",
              "osascript": "allow Script Editor (osascript's notifications) in System Settings > Notifications",
              "none": "no notification channel on this host: set $AGENTCTL_NOTIFY"}


@dataclass(frozen=True)
class Delivery:
    """What one notify() did: true when a channel got through; else why it reached nobody (cause) and what the owner
    does about it (fix)."""
    ok: bool
    cause: str = ""
    fix: str = ""

    def __bool__(self) -> bool:
        return self.ok


def _delivered(ok: bool, failures: Iterable[tuple[str, str, str]] = ()) -> Delivery:
    """failures: (channel, what it said, fix) per channel that failed."""
    if ok:
        return Delivery(True)
    failures = list(failures) or [("none", "no channel", NOTIFY_FIX["none"])]
    return Delivery(False, "; ".join(f"{c}: {w}" for c, w, _f in failures),
                    "; ".join(dict.fromkeys(f for _c, _w, f in failures)))


def _process_said(r: subprocess.CompletedProcess[bytes]) -> str:
    """A failed channel's exit code and the last line it printed (stderr's, else stdout's): the real cause, short."""
    def last(b: bytes | None) -> str:
        return next((x.strip() for x in reversed((b or b"").decode(errors="replace").splitlines()) if x.strip()), "")
    said = re.sub(r"\s+", " ", last(r.stderr) or last(r.stdout))[:140]
    return f"exit {r.returncode}" + (f": {said}" if said else "")


def _run_said(e: BaseException) -> str:
    """A channel that never exited: "timed out after N s", or the OS's error -- never the exception's str, whose
    argv (the whole notification text) buries the cause (2026-11-22: WN's "Command '['osascript', ..." cut at 140)."""
    if isinstance(e, subprocess.TimeoutExpired):
        return f"timed out after {e.timeout:g} s"
    if isinstance(e, OSError):
        return (e.strerror or type(e).__name__) + (f": {e.filename}" if e.filename else "")
    return type(e).__name__


def _channel(ch: str, argv: list[str], fix: str) -> tuple[str, str, str] | None:
    """Runs one channel: None when it got through, else (channel, what it said, the owner's fix)."""
    try:
        r = process_runner().run(argv, capture_output=True, timeout=knob_notify_timeout())
    except subprocess.TimeoutExpired as e:
        return ch, _run_said(e), NOTIFY_FIX_TIMEOUT.format(ch=ch)
    except (OSError, subprocess.SubprocessError) as e:
        return ch, _run_said(e), fix
    return None if r.returncode == 0 else (ch, _process_said(r), fix)


def notify(title: str, text: str, url: str | None = None, group: str | None = None) -> Delivery:
    """A macOS notification, clickable (opens `url` in Chrome) through terminal-notifier; on ANY failure of it (absent,
    not allowed in System Settings, a timeout) the osascript fallback (no click). $AGENTCTL_NOTIFY: a command run with
    (title, text, url) instead (the tests'). Returns a Delivery, true only when one of them got through (exit 0); else
    false, with its cause and the owner's fix -- the notifier records a delivery only on a true one
    (2026-11-03). Each channel is bounded by $AGENTCTL_NOTIFY_TIMEOUT (NOTIFY_TIMEOUT); none is retried."""
    cmd = knob_notify()
    if cmd:
        f = _channel(cmd, [cmd, title, text, url or ""], "fix the notification command ($AGENTCTL_NOTIFY)")
        return _delivered(f is None, [f] if f else ())
    if sys.platform != "darwin":
        return _delivered(False, [("none", "not macOS: no notification channel on this host", NOTIFY_FIX["none"])])
    failures = []
    tn = notifier_bin()
    if tn:
        f = _channel("terminal-notifier", notifier_argv(tn, title, text, url, group), NOTIFY_FIX["terminal-notifier"])
        if f is None:
            return _delivered(True)
        failures.append(f)
    f = _channel("osascript", ["osascript", "-e", f"display notification {applescript_string(text)} with title "
                               f"{applescript_string(title)} " 'sound name "Basso"'], NOTIFY_FIX["osascript"])
    if f is None:
        return _delivered(True)
    return _delivered(False, failures + [f])
