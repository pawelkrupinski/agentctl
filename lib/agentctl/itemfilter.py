# agentctl, part `itemfilter`: which items a bounded read of the store keeps (Store.items_where, and the client's fallback against a store before it)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Collection, Mapping


def item_kept(it: Mapping[str, Any], *, since: float | None = None, worktree: str | None = None, head: str | None = None,
              id_part: str | None = None) -> bool:
    """Whether item `it` passes every filter given (None: not asked). since: it entered its state at or after it.
    worktree: the BASE NAME of its data's worktree (a superset of the realpath a caller checks again: the store's host
    and the caller's may spell the path differently). head: its data's head sha. id_part: its id contains it. Pure: the
    store runs it over its rows and a client runs it over a whole kind read from a store that lacks the call, so the
    two agree."""
    data = it.get("data") or {}
    return ((since is None or float(it.get("entered_at") or 0) >= since)
            and (worktree is None or os.path.basename(str(data.get("worktree") or "").rstrip("/")) == worktree)
            and (head is None or data.get("head") == head)
            and (id_part is None or id_part in str(it["id"])))


def item_shown(it: Mapping[str, Any], data_keys: Collection[str] | None) -> dict[str, Any]:
    """Item `it` as a bounded read hands it on: its data cut to `data_keys` (None: whole). An item's data carries its
    history (a landed change's 9 KB of records, a red's runs and blame): a caller that reads three fields asks for
    three, and only those cross the tunnel."""
    if data_keys is None:
        return dict(it)
    data = it.get("data") or {}
    return {**it, "data": {k: data[k] for k in data_keys if k in data}}
