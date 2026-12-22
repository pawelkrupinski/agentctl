# agentctl, part `statusserve`: the status page served: bound on its port from a daemon thread, its url written for `status --open`, opened
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import threading
from typing import Any
from agentctl.caches import StatusMemos
from agentctl.watchknobs import knob_status_page, knob_status_port
from agentctl.core import print_error
from agentctl.machine import MachineProbe
from agentctl.storestate import port_open
from agentctl.status import status_cached
from agentctl.statusendpoint import STATUS_PAGE_FALLBACK, STATUS_PAGE_HOST, STATUS_PAGE_PORT, StatusServer, status_page_server
from agentctl.statusopen import write_status_page_file
from agentctl.ports import TimeSource


def _bind_status_page(port: int, why: list[str], machine: MachineProbe, memos: StatusMemos, clock: TimeSource) -> StatusServer | None:
    """The page's server on 127.0.0.1:port, or None -- the reason appended to `why`."""
    try:
        if port == STATUS_PAGE_PORT and port_open(port, timeout=0.5):
            why.append(f"port {port}: something already listens on it (not shadowed)")
            return None
        return status_page_server("127.0.0.1", port, machine, memos, clock)
    except (OSError, ValueError) as e:
        why.append(f"port {port}: {e}")
        return None


def status_page_start(machine: MachineProbe, page: dict[str, Any], memos: StatusMemos, clock: TimeSource) -> str | None:
    """Serve the page from a daemon thread of this process, once (page: the process's served page, Caches.status_page,
    its url and server once started): 127.0.0.1:80, else :3015 ($AGENTCTL_STATUS_PORT: that
    port alone; AGENTCTL_STATUS_PAGE=off: none). Writes status-page.json (its URL, for `status --open`). Returns the URL
    or None. Never raises."""
    if page.get("url"):
        return page["url"]
    if knob_status_page().lower() in ("0", "off", "no"):
        return None
    ports = ([int(knob_status_port())] if knob_status_port()
             else [STATUS_PAGE_PORT, STATUS_PAGE_FALLBACK])
    why: list[str] = []
    for p in ports:
        srv = _bind_status_page(p, why, machine, memos, clock)
        if srv is None:
            continue
        threading.Thread(target=srv.serve_forever, daemon=True, name="status-page").start()
        threading.Thread(target=lambda: status_warm(machine, memos, clock), daemon=True, name="status-warm").start()  # the first refresh has data
        url = f"http://{STATUS_PAGE_HOST}/" if p == 80 else f"http://{STATUS_PAGE_HOST}:{p}/"
        page.update(url=url, server=srv)
        if why:
            print_error(f"status page: {'; '.join(why)}: serving {url} instead")
        print_error(f"status page: {url} (127.0.0.1:{p})")
        write_status_page_file(url, p, why, clock.time())
        return url
    print_error(f"status page: not served ({'; '.join(why)})")
    return None


def status_warm(machine: MachineProbe, memos: StatusMemos, clock: TimeSource) -> None:
    try:
        status_cached(machine, memos, clock)
    except (Exception, SystemExit) as e:
        print_error(f"status page: the first read failed: {str(e)[:200]}")


