# agentctl, part `recoveryprobes`: the recovery conditions' probes: the route, the tunnel, the store token and the red-read access
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import SHORT, token_cache
from agentctl.storetoken import red_read_token, token_env_name, token_from_processor
from agentctl.forge import gh_json
from agentctl.tunnel import default_route, tunnel_ports, tunnel_probe
from agentctl.knobread import env_text


def probe_route(_a: dict[str, Any]) -> tuple[bool, str]:
    r = default_route()
    return (True, f"default route {r[0]} via {r[1]}") if r else (False, "no default route (offline)")


def probe_tunnel(_a: dict[str, Any]) -> tuple[bool, str]:
    r = tunnel_probe()
    return r == "ok", f"the store tunnel (localhost:{tunnel_ports()[0][0]}) {r}"


def probe_token(a: dict[str, Any]) -> tuple[bool, str]:
    """A token without `secrets`: the environment, this processor's own, or the processor's socket."""
    ns = a.get("ns") or "movies"
    if env_text("GH_TOKEN") or (ns == "movies" and env_text(token_env_name(SHORT["movies"]))) or token_cache.get(ns):
        return True, f"{ns} token present"
    tok = token_from_processor(SHORT["movies"]) if ns == "movies" else None
    return bool(tok), f"{ns} token " + ("held by the processor" if tok else "unavailable")


def probe_red_read(a: dict[str, Any]) -> tuple[bool, str]:
    """Every repo in a["repos"] has a reader token and its runs read."""
    for o_r in a.get("repos") or []:
        try:
            red_read_token(o_r)
            # listing: a read probe only (any answer proves the token reads)
            gh_json(o_r, "run", "list", "--limit", "1", "--json", "databaseId")
        except (Exception, SystemExit) as e:
            return False, f"{o_r}: {str(e).replace('agentctl: ', '')[:160]}"
    return True, "every watched repo's runs read"
