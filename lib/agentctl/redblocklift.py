# agentctl, part `redblocklift`: a red released from its live owner block
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.



def red_lift_block(store, it, block, why):
    """Release red it from its live owner block (the block itself when it holds only this red, else this red leaves its
    keys). Returns what it did, or None when no block holds it."""
    if not block:
        return None
    key = it["data"]["key"]
    keys = [k for k in (block.get("meta") or {}).get("keys") or [] if k != key]
    if keys:
        row = store.get(block["name"])
        store.set_meta(block["name"], row["epoch"], row["secret"], {"keys": keys})
        return f"left the block {block['name']}"
    store.revoke(block["name"], f"LIFTED: {why}")
    return f"its block {block['name']} lifted"
