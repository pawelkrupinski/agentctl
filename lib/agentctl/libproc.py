# agentctl, part `libproc`: a process's working directory and listening TCP ports from macOS libproc, with no lsof
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import ctypes
import ctypes.util
import struct
import sys
from typing import Callable, Iterable, Optional


# `lsof` closes every descriptor up to the per-process limit (kern.maxfilesperproc, 245760 here) each time it starts:
# the tick that asked for a few cwds every ~6 s made 7.4M of 10.6M syscalls in 30 s (fs_usage, 2026-12-06) and fed a
# runaway fseventsd. libproc answers the same question for one pid in one call and starts nothing.
PROC_PIDVNODEPATHINFO = 9  # <sys/proc_info.h>: struct proc_vnodepathinfo { vnode_info_path pvi_cdir, pvi_rdir; }
CWD_PATH_OFFSET = 152  # struct vnode_info (a 136-byte vinfo_stat, vi_type, vi_pad, vi_fsid) comes first
MAXPATHLEN = 1024
VNODE_PATH_INFO_SIZE = 2 * (CWD_PATH_OFFSET + MAXPATHLEN)  # cdir then rdir: PROC_PIDVNODEPATHINFO_SIZE, 2352

PidInfo = Callable[[int], Optional[bytes]]  # a pid's proc_vnodepathinfo, None where it cannot be read

# The sockets: PROC_PIDLISTFDS names a pid's descriptors ({int32 fd; uint32 fdtype}), PROC_PIDFDSOCKETINFO describes a
# socket one (struct socket_fdinfo, 792 bytes: a 24-byte proc_fileinfo, then socket_info). Offsets read from a live listener.
PROC_PIDLISTFDS = 1
PROC_PIDFDSOCKETINFO = 3
PROX_FDTYPE_SOCKET = 2
FDINFO_SIZE = 8
SOCKET_FDINFO_SIZE = 792
SOI_PROTOCOL = 180  # int: IPPROTO_TCP is 6
SOI_OPTIONS = 188  # short: SO_ACCEPTCONN (0x2) is set on a listening socket
INSI_LPORT = 268  # int: the local port, its first two bytes in network byte order
IPPROTO_TCP = 6
SO_ACCEPTCONN = 0x2

SocketInfos = Callable[[int], list[bytes]]  # a pid's socket_fdinfo, one per socket descriptor it holds


def parse_cwd(info: bytes) -> Optional[str]:
    """The working directory a proc_vnodepathinfo holds (its first path, NUL-terminated), None when it holds none."""
    if len(info) < CWD_PATH_OFFSET + MAXPATHLEN:
        return None
    path = info[CWD_PATH_OFFSET:CWD_PATH_OFFSET + MAXPATHLEN].split(b"\0", 1)[0]
    return path.decode("utf-8", "surrogateescape") or None


def read_cwds(pids: Iterable[int], pidinfo: PidInfo) -> dict[int, str]:
    """{pid: cwd} of the pids whose info `pidinfo` can read: a gone pid, or one of another user, is left out (as lsof did)."""
    found = ((pid, parse_cwd(info)) for pid in pids for info in [pidinfo(pid)] if info)
    return {pid: cwd for pid, cwd in found if cwd}


def listening_port(info: bytes) -> Optional[int]:
    """The local port a socket_fdinfo listens on, None for anything but a listening TCP socket."""
    if len(info) < INSI_LPORT + 4:
        return None
    protocol, = struct.unpack_from("=i", info, SOI_PROTOCOL)
    options, = struct.unpack_from("=h", info, SOI_OPTIONS)
    if protocol != IPPROTO_TCP or not options & SO_ACCEPTCONN:
        return None
    port, = struct.unpack_from("!H", info, INSI_LPORT)  # an int whose low 16 bits are the port, network order: its first two bytes
    return port


def pids_listening_on(pids: Iterable[int], ports: Iterable[str], sockets: SocketInfos) -> set[int]:
    """The `pids` holding a listening TCP socket on any of `ports`."""
    wanted = {int(p) for p in ports if p.isdigit()}
    return {pid for pid in pids if wanted & {listening_port(info) for info in sockets(pid)}}


def _libproc() -> Optional[ctypes.CDLL]:
    if sys.platform != "darwin":
        return None
    try:
        lib = ctypes.CDLL(ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib", use_errno=True)
        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        lib.proc_pidfdinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
    except (OSError, AttributeError):
        return None
    return lib


def pidinfo_of_libproc() -> Optional[PidInfo]:
    """The real reader of a pid's working directory info, or None where libproc is not here (anything but macOS)."""
    lib = _libproc()
    if lib is None:
        return None

    def pidinfo(pid: int) -> Optional[bytes]:
        buf = ctypes.create_string_buffer(VNODE_PATH_INFO_SIZE)
        got = lib.proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, buf, VNODE_PATH_INFO_SIZE)
        return buf.raw if got == VNODE_PATH_INFO_SIZE else None
    return pidinfo


def sockets_of_libproc() -> Optional[SocketInfos]:
    """The real reader of a pid's socket descriptors, or None where libproc is not here."""
    lib = _libproc()
    if lib is None:
        return None

    def sockets(pid: int) -> list[bytes]:
        size = lib.proc_pidinfo(pid, PROC_PIDLISTFDS, 0, None, 0)
        if size <= 0:
            return []
        listing = ctypes.create_string_buffer(size + 16 * FDINFO_SIZE)  # room for descriptors opened meanwhile
        got = lib.proc_pidinfo(pid, PROC_PIDLISTFDS, 0, listing, len(listing))
        found = []
        for off in range(0, max(got, 0) - FDINFO_SIZE + 1, FDINFO_SIZE):
            fd, kind = struct.unpack_from("=iI", listing.raw, off)
            info = ctypes.create_string_buffer(SOCKET_FDINFO_SIZE)
            if kind == PROX_FDTYPE_SOCKET and lib.proc_pidfdinfo(pid, fd, PROC_PIDFDSOCKETINFO, info, SOCKET_FDINFO_SIZE) == SOCKET_FDINFO_SIZE:
                found.append(info.raw)
        return found
    return sockets
