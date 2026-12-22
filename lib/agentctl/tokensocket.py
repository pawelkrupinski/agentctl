# agentctl, part `tokensocket`: the processor token hand-off's socket: where it listens, the request for its token and the token handed to it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from agentctl.statefile import note_failure
from agentctl.storeknobs import knob_sock_dir
from agentctl.repos import movies_repo_path
from agentctl.waitingdir import waiting_state


def processor_sock() -> str:
    """The movies processor's token socket on this host."""
    return token_sock_path(waiting_state(movies_repo_path())[0])


def token_request(path: str, timeout: float = 3) -> str:
    """Ask the processor's socket for the token; its answer ('' when it holds none). The processor answers as soon as
    it has read the request and closes its end, so by the time this side half-closes, the connection may already be
    gone: on macOS shutdown() then raises ENOTCONN (test_token flaked on it under load, and a real lookup returned
    no token). The half-close is only a courtesy -- the answer is already in this socket's buffer -- so it may fail."""
    import socket
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(path)
        s.sendall(TOKEN_REQUEST)
        try:
            s.shutdown(socket.SHUT_WR)
        except OSError as e:
            note_failure("token socket shutdown failed", e)
        chunks: list[bytes] = []
        while True:
            b = s.recv(4096)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks).decode().strip()


# THE TOKEN HAND-OFF. The processor as a launchd service, or detached once its land exits, gets no answer from the vault
# (an unlock belongs to the session that made it). So it listens on a unix socket (0600, in a 0700 directory) and a
# process that can read the vault -- every `land` that joins `waiting`, `land status` / `release`, any command whose
# token() read the vault (seed_processor), and the watchdog's kick (kick_processor) -- hands it the token. It lives only in the processor's memory and environment (a re-exec keeps it; the push's hook and the watches it
# starts inherit it), never on disk. Until it has one, the gate is unread: taken as red, said once in the inbox.
def token_sock_path(d: str) -> str:
    import hashlib
    base = knob_sock_dir() or f"/tmp/agentctl-{os.getuid()}"  # short: a socket path is <= 104 bytes
    return os.path.join(base, hashlib.sha1(os.path.abspath(d).encode()).hexdigest()[:12] + ".sock")


TOKEN_SHAPE = re.compile(r"[\w.~+/=-]{8,512}")


TOKEN_REQUEST = b"?token\n"  # a client asking the processor for its token (not shaped like one)


def hand_token(path: str, tok: str):
    """Ask the processor at socket `path` for the token it holds and hand it `tok` when it holds another or none: True
    when handed over, False when it already held it, None when nothing answered."""
    import socket
    try:
        if token_request(path) == tok:
            return False
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(3)
            s.connect(path)
            s.sendall(tok.encode())
        return True
    except OSError:
        return None
