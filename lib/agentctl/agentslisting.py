# agentctl, part `agentslisting`: the kept `claude agents` listing: its file, shared by every process's session polls
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any

from agentctl.clock import wall_epoch
from agentctl.fixerknobs import knob_agents_cache_ttl
from agentctl.paths import state_root
from agentctl.statefile import mtime, read_record, write_json_file


def agents_cache_path() -> str:
    return state_root("claude-agents.json")


def keep_listing(listing_of: dict[str, Any], rows: list[dict[str, Any]] | None) -> None:
    """Keep a listing just read (None: unread, nothing to keep); `listing_of`: what it answers for."""
    if rows is not None:
        write_json_file(agents_cache_path(), {**listing_of, "rows": rows})


def rows_of(rec: dict[str, Any], listing_of: dict[str, Any], age: float, ttl: float) -> list[dict[str, Any]] | None:
    """The kept record's rows when it is under `ttl` s old and answers for `listing_of`, else None."""
    rows = rec.get("rows")
    theirs = {k: v for k, v in rec.items() if k != "rows"}
    return rows if age < ttl and theirs == listing_of and isinstance(rows, list) else None


def kept_listing(listing_of: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The kept listing when it still answers, else None; its file's mtime is its age."""
    path = agents_cache_path()
    return rows_of(read_record(path) or {}, listing_of, wall_epoch() - mtime(path), knob_agents_cache_ttl())
