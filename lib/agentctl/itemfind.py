# agentctl, part `itemfind`: the BOUNDED read of a kind's items -- the one place a caller asks the store for part of a kind
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Collection
from agentctl.itemfilter import ItemWhere, items_where
from agentctl.lander import LANDER_KEEP  # noqa: F401  (re-exported: the window a landing's records are read over)
from agentctl.ports import Item, ItemStore
from agentctl.statemachines import open_states
from agentctl.store import StoreLacksCall


def find_items(st: ItemStore, typ: str, states: Collection[str] | None = None, *, since: float | None = None,
               worktree: str | None = None, head: str | None = None, id_part: str | None = None,
               data_keys: Collection[str] | None = None) -> list[Item]:
    """The items of typ in `states` (None: any) that pass the filters, the store filtering them (API 5,
    Store.items_where): only the matches cross the laptop's tunnel (2026-12-23: `items("change")` is 19.9 MB,
    `items("red")` 5.1 MB). A store before the call, or a test's fake without it, answers from the whole kind, filtered
    here by the store's own predicate: the same answer, the whole kind read."""
    where = ItemWhere(since, worktree, head, id_part, None if data_keys is None else tuple(data_keys))
    if not hasattr(st, "items_where"):
        return items_where(st.items(typ, states), where)
    try:
        return st.items_where(typ, None if states is None else list(states), where.wire())
    except StoreLacksCall:
        return items_where(st.items(typ, states), where)


def open_or_recent(st: ItemStore, typ: str, since: float, data_keys: Collection[str] | None = None) -> list[Item]:
    """The items of typ still open and those that entered their state at or after `since`, each once: a read over a
    window that must also see what is open however old (one call each: the open ones, then the window's)."""
    live = find_items(st, typ, open_states(typ), data_keys=data_keys)
    return by_id(live + find_items(st, typ, since=since, data_keys=data_keys))


def open_or_kept(st: ItemStore, typ: str, data_keys: Collection[str] | None = None) -> list[Item]:
    """The items of typ still open and those a landing's records keep (LANDER_KEEP): what blame and the fix checks read."""
    return open_or_recent(st, typ, st.clock() - LANDER_KEEP, data_keys)


def by_id(items: list[Item]) -> list[Item]:
    """The items, each id once (the last of its copies)."""
    return list({it["id"]: it for it in items}.values())
