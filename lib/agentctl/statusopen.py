# agentctl, part `statusopen`: the status page's address: status-page.json, written when it is served and read by `status --open`, which opens it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.procrunner import process_runner
from agentctl.statefile import read_json_file, write_json
from agentctl.core import print_error
from agentctl.paths import state_root
from agentctl.statusendpoint import STATUS_PAGE_HOST
from agentctl.knobread import env_value


def status_page_file():
    return state_root("status-page.json")


def write_status_page_file(url: str, port: int, why: list[str], now: float) -> None:
    """status-page.json: where the page is served (`status --open` reads it); a failed write only says so."""
    try:
        write_json(status_page_file(), {"url": url, "port": port, "pid": os.getpid(), "at": now, "fallback": why})
    except OSError as e:
        print_error(f"status page: {status_page_file()} not written: {e}")


def status_page_url():
    return read_json_file(status_page_file()).get("url") or f"http://{STATUS_PAGE_HOST}/"


def status_page_open():
    url = status_page_url()
    print(url)
    process_runner().run([env_value("AGENTCTL_OPEN", "open"), url], capture_output=True, timeout=30)
    return 0
