# agentctl, part `itemfilter`: which items a bounded read of the store keeps, and what of each it hands on (Store.items_where, and the client's fallback against a store before it)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Collection, Mapping, NamedTuple


class ItemWhere(NamedTuple):
    """What a bounded read asks of a kind's items (None: not asked). since: the item entered its state at or after it.
    worktree: the BASE NAME of its data's worktree (a superset of the realpath a caller checks again: the store's host
    and the caller's may spell the path differently). head: its data's head sha. id_part: its id contains it. data_keys:
    only these keys of its data are handed on (an item's data carries its history, a landed change's 9 KB of records: a
    reader of three fields asks for three and only those cross the tunnel)."""
    since: float | None = None
    worktree: str | None = None
    head: str | None = None
    id_part: str | None = None
    data_keys: tuple[str, ...] | None = None

    def wire(self) -> dict[str, Any]:
        """The asked filters, as the store's call carries them."""
        return {k: v for k, v in self._asdict().items() if v is not None}

    @staticmethod
    def of(wire: Mapping[str, Any]) -> "ItemWhere":
        """The filters a call carried; a name it does not know is refused (TypeError), never ignored."""
        unknown = set(wire) - set(ItemWhere._fields)
        if unknown:
            raise TypeError(f"items_where: no filter {sorted(unknown)}")
        keys = wire.get("data_keys")
        return ItemWhere(wire.get("since"), wire.get("worktree"), wire.get("head"), wire.get("id_part"),
                         None if keys is None else tuple(keys))


def item_kept(it: Mapping[str, Any], where: ItemWhere) -> bool:
    """Whether item `it` passes the filters `where` asks. Pure: the store runs it over its rows and a client runs it
    over a whole kind read from a store that lacks the call, so the two agree."""
    data = it.get("data") or {}
    if where.since is not None and float(it.get("entered_at") or 0) < where.since:
        return False
    seen = {"worktree": os.path.basename(str(data.get("worktree") or "").rstrip("/")), "head": data.get("head")}
    asked = {"worktree": where.worktree, "head": where.head}
    if any(want is not None and seen[k] != want for k, want in asked.items()):
        return False
    return where.id_part is None or where.id_part in str(it["id"])


def items_where(items: Collection[Mapping[str, Any]], where: ItemWhere) -> list[dict[str, Any]]:
    """The items that pass `where`, their data cut to its data_keys."""
    keys = where.data_keys
    return [dict(it) if keys is None else {**it, "data": {k: (it.get("data") or {})[k] for k in keys if k in (it.get("data") or {})}}
            for it in items if item_kept(it, where)]
