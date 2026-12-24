# agentctl, part `statuslogs`: an agent's logs and last words on the status page: a run's log tails and bodies, the lease marker stripped, the transcript's last assistant text
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.escalationtable import re
from agentctl.govpool import json
from agentctl.statefile import mtime, tail_bytes
from agentctl.textfiles import glob_paths
from agentctl.paths import reds_dir
from agentctl.livestream import live_mask_text
from agentctl.redrecord import lease_is_live
from agentctl.leases import lease_meta


STATUS_LOG_TAIL = 40            # lines of each log shown in the page


STATUS_LOG_MAX = 2 << 20        # bytes /log serves (the file's tail)


STATUS_LOG_SUFFIXES = (".log", ".out", ".txt")


def status_strip_lease(r: dict[str, Any] | None, t: float) -> dict[str, Any] | None:
    """A lease row for the page: never its secret."""
    if not r:
        return None
    m = lease_meta(r)
    return {"name": r.get("name"), "holder": r.get("holder") or None, "live": lease_is_live(r, t), "epoch": r.get("epoch"),
            "acquired_at": r.get("acquired_at"), "renewed_at": r.get("renewed_at"), "expires_at": r.get("expires_at"),
            "max_until": r.get("max_until"), "progress": r.get("progress"), "kind": m.get("kind"), "note": m.get("note"),
            "worktree": m.get("worktree"), "pid": m.get("pid"), "tier": m.get("tier"), "run": m.get("run"),
            "workflow": m.get("workflow"), "log": m.get("log")}


def status_log_body(path: str, max_bytes: int | None = None) -> tuple[bytes, int]:
    """(/log's body, the file's size): the file's tail, and when it is short (just rotated), the tail of its newest
    rotated part (<path>.1) before it, marked."""
    max_bytes = max_bytes or STATUS_LOG_MAX
    body, size = tail_bytes(path, max_bytes)
    prev = f"{path}.1"
    if size < max_bytes and os.path.isfile(prev):
        older, _s = tail_bytes(prev, max_bytes - size)
        body = older + f"\n---- rotated: the above is the end of {os.path.basename(prev)} ----\n".encode() + body
    return body, size


def status_tail(path: str, lines: int = STATUS_LOG_TAIL, max_bytes: int = 64 << 10) -> str | None:
    """The log's last lines, MASKED (live_mask_text): the page serves them."""
    try:
        data = tail_bytes(path, max_bytes)[0].decode("utf-8", "replace")
    except OSError:
        return None
    return live_mask_text("\n".join(data.splitlines()[-lines:]))


def _assistant_texts(content: Any) -> list[Any]:
    """The text blocks of a transcript message's content (a list of blocks, or one string)."""
    if isinstance(content, list):
        return [c.get("text") for c in content if isinstance(c, dict) and c.get("type") == "text" and c.get("text")]
    return [content] if isinstance(content, str) else []


def status_transcript_last(path: str, max_bytes: int = 256 << 10) -> tuple[str | None, str | None]:
    """(the last assistant text, its time) of a claude transcript (.jsonl): what the agent last said it is doing."""
    try:
        lines = tail_bytes(path, max_bytes)[0].decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return None, None
    for ln in reversed(lines):
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if rec.get("type") != "assistant":
            continue
        texts = _assistant_texts((rec.get("message") or {}).get("content"))
        if texts:
            return live_mask_text(texts[-1][-600:]), rec.get("timestamp")
    return None, None


def status_agent_logs(run: str | int | None) -> list[dict[str, Any]]:
    """The fixer's logs in its run's reds dir (fixer.log, claude-N.log, ...), newest first, each with its tail."""
    if not re.fullmatch(r"\d+", str(run or "")):  # a lease's meta (any store user's): never a path of its own
        return []
    files = [p for p in glob_paths(reds_dir(str(run), "*")) if p.endswith(STATUS_LOG_SUFFIXES) and os.path.isfile(p)]
    files.sort(key=mtime, reverse=True)
    return [{"path": p, "name": os.path.basename(p), "size": os.path.getsize(p), "mtime": mtime(p), "tail": status_tail(p)}
            for p in files[:4]]
