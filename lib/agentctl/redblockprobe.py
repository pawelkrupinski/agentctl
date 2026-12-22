# agentctl, part `redblockprobe`: the probe that clears a block: the outage's own, a named one, or the red's workflow going green; it must still fail
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Callable
from agentctl.answer import Answer
from agentctl.conditionregistry import ConditionRegistry
from agentctl.conditions import probe_http, probe_tcp, probe_words, probe_workflow_green, run_probe
from agentctl.redblocktarget import NotBlocked


def named_probe(o_r: str, a: Any, now: Callable[[], float]) -> Any:
    """The probe --until-green / --until-http / --until-tcp names, or None."""
    if a.until_green:
        return run_probe(partial(probe_workflow_green, now=now), {"repo": o_r, "workflow": a.until_green})
    if a.until_http:
        return run_probe(probe_http, {"url": a.until_http})
    if a.until_tcp:
        host, _, port = a.until_tcp.rpartition(":")
        return run_probe(probe_tcp, {"host": host, "port": int(port)})
    return None


def pick_probe(o_r: str, a: Any, cause: Any, old: Any, om: Any, name: Any, n: str, registry: ConditionRegistry,
               now: Callable[[], float]) -> Any:
    """The run probe that clears the block: the outage's own (attaching to its ONE lease), a named one
    (--until-green / --until-http / --until-tcp), or the red's own workflow going green; NotBlocked when none."""
    if not (a.until_green or a.until_http or a.until_tcp):
        if old:
            return run_probe(registry.check(om["probe"]["kind"]), om["probe"]["args"])
        if cause:
            raise NotBlocked(2, f"no open cause {cause!r} to attach to; open it with its probe: --cause {cause} "
                                "--until-green <workflow> | --until-http <url> | --until-tcp <host:port>")
    probe = named_probe(o_r, a, now) or (run_probe(partial(probe_workflow_green, now=now), {"repo": o_r, "workflow": name}) if name else None)
    if probe:
        return probe
    raise NotBlocked(2, f"#{n}'s workflow is unknown, so no probe can clear the block; name one: --until-green "
                        "<workflow> | --until-http <url> | --until-tcp <host:port>")


def unclear_probe(o_r: str, a: Any, cause: Any, old: Any, om: Any, name: Any, n: str, items: list[Any],
                  registry: ConditionRegistry, now: Callable[[], float]) -> tuple[Any, str]:
    """The probe that clears the block, which must still fail (else nothing waits on the owner), with reds to block,
    and its words (conditions.probe_words)."""
    iprobe = pick_probe(o_r, a, cause, old, om, name, n, registry, now)
    if iprobe.ok is Answer.YES:
        raise NotBlocked(1, f"{probe_words(iprobe.kind, iprobe.args)} already ({iprobe.detail}): nothing waits on the "
                            f"owner -- `red claim {n}` and fix it")
    if not items:
        raise NotBlocked(1, f"#{n} names no red on main")
    return iprobe, probe_words(iprobe.kind, iprobe.args)
