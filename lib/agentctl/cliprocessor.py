# agentctl, part `cliprocessor`: the processor of this host's role, wired from the process's context (the composition root's: cli)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.conditionregistry import ConditionRegistry
from agentctl.clock import Clock
from agentctl.context import Context
from agentctl.core import host_role
from agentctl.gitrepo import SubprocessGitRepo
from agentctl.repos import bin_repo
from agentctl.agentgovernor import GovernorAdmission
from agentctl.syncprocessor import sync_processor
from agentctl.serverprocessor import server_processor


def host_processor(clock: Clock, store: Any, registry: ConditionRegistry, ctx: Context) -> Callable[..., int]:
    """What `waiting run` starts: the processor of this host's role (ci-runner's reconciler, or the laptop's sync), over the
    lookups its steps read -- the one place the process's context is unpacked for it."""
    caches = ctx.caches
    if host_role() == "server":
        def run_server(repo: str, once: bool = False, service: bool = False) -> int:
            return server_processor(
                repo, clock, store, registry, once, service, batch_said=caches.batch_said, behind_said=caches.behind_said,
                blocker=caches.status.blocker, bounded=caches.bounded, code_restart=caches.code_restart, detached=ctx.runner.detached,
                flow_bounds=caches.flow_bounds, identity_known=caches.identity_known, inbox=ctx.inbox, kept_known=caches.kept_known,
                lander_landed_at=caches.lander_landed_at, landed_looked=caches.landed_looked, link_reads=caches.link_reads, sleeps=ctx.sleeps,
                machine=ctx.machine, main_fetched=caches.main_fetched, missing_row_said=caches.missing_row_said,
                never_green_at=caches.never_green_at, others_said=caches.others_said, overlap_known=caches.overlap_known,
                policy_said=caches.policy_said, production=caches.production, ran_at=caches.ran_at, retired=caches.retired,
                runs=ctx.runs, step_errors=caches.step_errors, tick_facts=caches.tick_facts, trailer_fixes=caches.trailer_fixes,
                zombies_seen=caches.zombies_seen, looks=caches.main_looks, leases=ctx.leases)
        return run_server

    live_path = bin_repo()  # this host's agentctl checkout, the one `binfollow` keeps on green (None: no checkout, ci-runner)

    def run_sync(repo: str, once: bool = False, service: bool = False) -> int:
        return sync_processor(
            repo, clock, store, registry, once, service, bounded=caches.bounded, code_restart=caches.code_restart,
            detached=ctx.runner.detached, identity_known=caches.identity_known, landed_looked=caches.landed_looked,
            governor=GovernorAdmission(ctx.machine, ctx.leases, clock), machine=ctx.machine, production=caches.production, ran_at=caches.ran_at, regen_answered=caches.regen_answered,
            route_seen=caches.route_seen, runs=ctx.runs, status=caches.status, status_page=caches.status_page,
            step_errors=caches.step_errors, tick_facts=caches.tick_facts, zombies_seen=caches.zombies_seen, inbox=ctx.inbox,
            live=SubprocessGitRepo(live_path, ctx.runner) if live_path else None, leases=ctx.leases)
    return run_sync
