# agentctl, part `systemdsocket`: the listen socket systemd's .socket unit passes a service (sd_listen_fds(3)) -- the one adapter that reads it
import os
import socket
from typing import Mapping

SD_LISTEN_FDS_START = 3      # systemd's first passed descriptor


def systemd_listen_fd(environ: Mapping[str, str], pid: int) -> int | None:
    """The listen descriptor systemd's socket unit passed this process (LISTEN_PID is its own pid and LISTEN_FDS is 1 or
    more: sd_listen_fds), or None -- the laptop's and the tests' case, where the store binds itself."""
    passed = environ.get("LISTEN_FDS", "")
    if environ.get("LISTEN_PID") != str(pid) or not passed.isdigit() or int(passed) < 1:
        return None
    return SD_LISTEN_FDS_START


def inherited_listen_socket() -> socket.socket | None:
    """The bound, listening socket systemd handed this process, or None when it was started without one."""
    fd = systemd_listen_fd(os.environ, os.getpid())
    return None if fd is None else socket.socket(fileno=fd)
