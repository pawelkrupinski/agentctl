# agentctl, part `itemfind`: the BOUNDED read of a kind's items -- the one place a caller asks the store for part of a kind
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Collection
from agentctl.itemfilter import item_kept, item_shown
from agentctl.ports import Item, ItemStore
from agentctl.statemachines import open_states
from agentctl.store import StoreLacksCall


def _whole_kind_filtered(st: ItemStore, typ: str, states: Collection[str] | None, since: float | None, worktree: str | None,
                         head: str | None, id_part: str | None, data_keys: Collection[str] | None) -> list[Item]:
    """What a store before API 5 (or a test's fake) answers with: the kind's items in `states`, filtered here by the
    store's own predicate -- the same answer, the whole kind read."""
    return [item_shown(it, data_keys) for it in st.items(typ, states)
            if item_kept(it, since=since, worktree=worktree, head=head, id_part=id_part)]


def find_items(st: ItemStore, typ: str, states: Collection[str] | None = None, *, since: float | None = None,
               worktree: str | None = None, head: str | None = None, id_part: str | None = None,
               data_keys: Collection[str] | None = None) -> list[Item]:
    """The items of typ in `states` (None: any) that pass itemfilter.item_kept, the store filtering them (API 5,
    Store.items_where): only the matches cross the laptop's tunnel (2026-12-23: `items("change")` is 19.9 MB,
    `items("red")` 5.1 MB). data_keys: only these keys of each item's data cross (a reader of three fields of a 9 KB
    record asks for three). A store before the call, or a test's fake without it, answers from the whole kind."""
    if not hasattr(st, "items_where"):
        return _whole_kind_filtered(st, typ, states, since, worktree, head, id_part, data_keys)
    try:
        return st.items_where(typ, None if states is None else list(states), since, worktree, head, id_part,
                              None if data_keys is None else list(data_keys))
    except StoreLacksCall:
        return _whole_kind_filtered(st, typ, states, since, worktree, head, id_part, data_keys)


def open_or_recent(st: ItemStore, typ: str, since: float, data_keys: Collection[str] | None = None) -> list[Item]:
    """The items of typ still open and those that entered their state at or after `since`, each once: a read over a
    window that must also see what is open however old (one call each: the open ones, then the window's)."""
    live = find_items(st, typ, open_states(typ), data_keys=data_keys)
    return list({it["id"]: it for it in live + find_items(st, typ, since=since, data_keys=data_keys)}.values())
