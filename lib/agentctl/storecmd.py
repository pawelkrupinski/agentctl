# agentctl, part `storecmd`: the `agentctl store` commands: serve, token, use
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import threading
import time
from typing import Any, Callable
from agentctl.storeauth import (
    store_secret, store_secret_path, store_token_issue, store_token_revoke, store_tokens_load)
from agentctl.core import print_error
from agentctl.paths import state_root
from agentctl.sbtprocess import signal
from agentctl.store import Store
from agentctl.ciruns import CiRuns
from agentctl.remotestore import RemoteStore, STORE_PORT
from agentctl.storeapi import StoreAPI, store_server
from agentctl.systemdsocket import inherited_listen_socket
from agentctl.caches import MainLooks


def cmd_store(a: Any, *, clock: Callable[[], float], runs: CiRuns, link_reads: dict[Any, Any], looks: MainLooks) -> Any:
    """`agentctl store serve --listen ADDR:PORT --allow-user U... --metrics-user U...` (ci-runner);
    `agentctl store use URL` (the laptop: which store its sync and agents use)."""
    if a.scmd == "token":
        return store_token_command(a, clock())
    if a.scmd == "use":
        return store_use_command(a, clock)
    return store_serve_command(a, clock=clock, runs=runs, link_reads=link_reads, looks=looks)


def store_token_command(a: Any, now: float) -> int:
    """`agentctl store token issue|revoke|list`: the store's tokens, the issued one printed on stdout."""
    if a.tcmd == "issue":
        tid, tok = store_token_issue(a.user, a.name, now)
        print_error(f"store token {tid} for {a.user} issued (revoke: agentctl store token revoke {tid})")
        print(tok)
    elif a.tcmd == "revoke":
        rec = store_token_revoke(a.id, now)
        print(f"revoked {a.id} ({rec.get('user')} {rec.get('name') or ''})".rstrip())
    else:
        for tid, rec in sorted(store_tokens_load().items(), key=lambda x: x[1].get("issued", "")):
            print(f"{tid}  {rec.get('user'):<14} {rec.get('name') or '-':<14} issued {rec.get('issued')}"
                  + (f"  REVOKED {rec.get('revoked')}" if rec.get("revoked") else ""))
    return 0


def store_use_command(a: Any, clock: Callable[[], float]) -> int:
    """`agentctl store use URL`: this machine's store from now on, once it answers with this token."""
    RemoteStore(a.url, clock=clock).state()  # it answers, with this token, before anything relies on it
    os.makedirs(state_root(), exist_ok=True)
    with open(state_root("store.url"), "w") as f:
        f.write(a.url + "\n")
    print(f"store: {a.url} (every agentctl process here; the sync re-reads it at its next start)")
    return 0


def store_serve_command(a: Any, *, clock: Callable[[], float], runs: CiRuns, link_reads: dict[Any, Any], looks: MainLooks) -> int:
    """`agentctl store serve`: the file store behind its API, its leases extended by the downtime, until stopped."""
    host, _, port = a.listen.rpartition(":")
    st = Store(path=state_root("store.db"), clock=clock)
    gap = store_grace(st)
    if gap:
        print_error(f"store: down {int(gap)} s; every live lease extended by that")
    if not store_secret():
        raise SystemExit(f"agentctl store serve: no secret at {store_secret_path()} yet "
                         "(`agentctl store token issue --user <login>` makes it)")
    api = StoreAPI(st, a.allow_user or [], a.metrics_user or [], runs=runs, link_reads=link_reads, looks=looks)
    listen_socket = inherited_listen_socket()
    srv = store_server(api, host or "127.0.0.1", int(port or STORE_PORT), listen_socket=listen_socket)
    threading.Thread(target=store_alive_beat, args=(st,), daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown, daemon=True).start())
    print_error(f"store: serving {state_root('store.db')} on {host}:{port}{' (socket from systemd)' if listen_socket is not None else ''}, auth {a.auth} (allow {','.join(api.allow) or '-'}; metrics "
        f"{','.join(api.metrics) or '-'})")
    srv.serve_forever()
    return 0


def store_alive_beat(st: Any) -> None:
    """Every 30 s the store's `last_alive` (store_grace reads it at the next start to extend the leases by the downtime)."""
    while True:
        time.sleep(30)  # wall: waits on and times real processes and threads
        try:
            st.meta_set("last_alive", st.clock())
        except Exception as e:
            print_error(f"store: last_alive not written ({e})")


def store_grace(st: Store, now_: float | None = None) -> float:
    """§6.2 'Store downtime grace': at the service's start every live lease is extended by the time the store was down
    (meta last_alive), so a store restart never expires everyone at once. Returns the gap applied."""
    now_ = now_ if now_ is not None else st.clock()
    last = float(st.meta_get("last_alive") or 0)
    gap = now_ - last if last else 0
    if gap > 60:
        c = st.db()
        try:
            c.execute("UPDATE leases SET expires_at=expires_at+?, max_until=max_until+? WHERE holder!='' AND expires_at>?",
                      (gap, gap, last))
        finally:
            c.close()
    st.meta_set("last_alive", now_)
    return gap if gap > 60 else 0
