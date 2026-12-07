# agentctl, part `sourceevidence`: THE METRICS LEAF for a source-blocked ask -- Prometheus on monitoring-1 reached through the shared ssh master
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# Prometheus listens on the fleet's private 10.20.0.11:9090, reachable from monitoring-1 only, so a read is `ssh monitoring-1
# curl` over the master checkvlssh.SshLogStore rides (the same route; READ-ONLY). NEVER A FRESH AUTHENTICATION: with no live
# master (`ssh -O check`) nothing is read and the evidence says so, so the owner is asked.

import json
import shlex
from typing import Any
from agentctl.core import run_cmd
from agentctl.standingdecision import (SourceEvidence, SourceRow, StandingDecision, evidence_line, evidence_refusal, source_named,
                                       standing_decision)

HOST = "monitoring-1"
BASE = "http://10.20.0.11:9090"
METRIC = "kinowo_worker_source_http_total"


def selector(source: str, extra: str = "") -> str:
    return f'{METRIC}{{source="{source}"{extra}}}'


def by_country(source: str, extra: str = "") -> str:
    return f"sum by (country) (increase({selector(source, extra)}[6h]))"


def firing_alert(source: str) -> str:
    return f'ALERTS{{alertname="ScrapeSourceBlocked",alertstate="firing",source="{source}"}}'


def query(promql: str, host: str = HOST, base: str = BASE) -> list[dict[str, Any]]:
    """The instant vector of `promql`; OSError when ssh or Prometheus refuses."""
    remote = shlex.join(["curl", "-sS", "--fail", "-m", "30", f"{base}/api/v1/query", "--data-urlencode", f"query={promql}"])
    r = run_cmd(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, remote], timeout=45)
    if r.returncode != 0:
        raise OSError(f"query failed ({r.returncode}): {str(r.stderr)[:160]}")
    body = json.loads(str(r.stdout))
    if body.get("status") != "success":
        raise OSError(f"prometheus answered {str(body)[:160]}")
    return list(body["data"]["result"])


def by_label(vector: list[dict[str, Any]]) -> dict[str, float]:
    return {x["metric"].get("country", ""): float(x["value"][1]) for x in vector}


def source_evidence(source: str | None, host: str = HOST) -> SourceEvidence:
    """What the metrics say about `source` (None: nothing to look up), read ONCE for the ask; never raises."""
    if source is None:
        return SourceEvidence()
    if run_cmd(["ssh", "-O", "check", host], timeout=10).returncode != 0:
        return SourceEvidence(problem=f"no live ssh master for {host}, the metrics were not read")
    try:
        blocked = by_label(query(by_country(source, ',outcome="http_403"'), host))
        attempts = by_label(query(by_country(source), host))
        firing = tuple(sorted(by_label(query(firing_alert(source), host))))
    except (OSError, ValueError, KeyError, IndexError) as e:
        return SourceEvidence(problem=f"the metrics could not be read: {e}")
    return SourceEvidence(tuple(SourceRow(c, blocked.get(c, 0.0), n) for c, n in sorted(attempts.items())), firing)


def standing_verdict(category: str | None, question: str) -> tuple[StandingDecision | None, str]:
    """The standing decision the ask matches AND the metrics confirm, else (None, why not) -- the owner is asked, the evidence
    read shown. Read once per ask: the words alone never decide a decision that names its evidence (`evidence`)."""
    standing = standing_decision(category, question)
    if standing is None or not standing.evidence:
        return standing, ""
    source = source_named(question)
    evidence = source_evidence(source)
    why = evidence_refusal(source, evidence)
    return (None, f"{standing.id}: {why}; {evidence_line(source, evidence)}") if why else (standing, "")
