# agentctl, part `changeitems`: the change items a land, a refs sweep and an orphan pass read: one worktree's, one head's, a window's -- never every change
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.itemfind import find_items, open_or_recent
from agentctl.ports import Item, ItemStore
from agentctl.statemachines import open_items

LAST_CHANGE_WINDOW = 14 * 86400  # s back a worktree's newest change is looked for (a cancel older than it no longer bars a re-submit)


# AN ORPHAN IS SUBMITTED ONLY WHEN NOTHING ELSE CARRIES IT (ISSUE 20261030T165514-e5f431). At 15:50:59Z maintain
# re-submitted ~/projects/movies-wt-review with no session behind it: its commits were checked only against
# origin/main, while the open change movies-wt-ci-5 already carried them -- a duplicate in the shared queue. Now, before
# the one submit: (a) an open change item whose head carries every one of its commits (cherry_landed, the landed-by-
# content helper, against that head) covers it: no submit, no condition -- that change's verdict reaches its author, and
# once it lands the orphan is gone by the same helper; (b) a worktree whose last change item was CANCELLED is never
# re-submitted: a person cancelled it, so UNLANDED ORPHAN goes to a person at once. Any other orphan still gets its
# one submit (design §11 I9) -- turning every orphan into a condition (option c) would leave real finished work, the
# common case, waiting on the owner.
def worktree_change_items(wt: str, store: ItemStore) -> dict[str, Any]:
    """{"open": [the open change items], "last": this worktree's newest change item (any state, within the window) or None}."""
    try:
        opened = open_items(store, "change")
        theirs = find_items(store, "change", since=store.clock() - LAST_CHANGE_WINDOW, worktree=os.path.basename(wt.rstrip("/")))
    except (Exception, SystemExit):
        return {"open": [], "last": None}
    rw = os.path.realpath(wt)
    mine = sorted((i for i in theirs if os.path.realpath(str((i.get("data") or {}).get("worktree") or "")) == rw),
                  key=lambda i: i["id"])
    return {"open": opened, "last": mine[-1] if mine else None}


def changes_of_head(store: ItemStore, repo: str, head: str) -> list[Item]:
    """The change items of worktree `repo` submitted at `head` (the store keeps the worktree's base name and the head;
    the realpath is read again here)."""
    rp = os.path.realpath(repo)
    return [it for it in find_items(store, "change", head=head, worktree=os.path.basename(repo.rstrip("/")))
            if os.path.realpath((it.get("data") or {}).get("worktree") or "") == rp]


def land_ref_changes(store: ItemStore, since: float) -> dict[str, Item]:
    """{id: item} of the change items still open and of those that moved at or after `since`."""
    return {it["id"]: it for it in open_or_recent(store, "change", since)}
