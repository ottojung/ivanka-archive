"""Explicit production adapter for the neutral concurrent dispatcher.

The global worker inode is a shared barrier for ordinary arms, including
posthoc publication, and remains exclusive for registry changes, old-style
campaigns and maintenance. A second coordinator cannot run this loop.
"""
import hashlib
import logging
import os
from itertools import islice

from benchmarks.kernel_accounting.profile import ResourceProfile
from fail_closed_guard import parallel_recovery_sweep, resource_pool
from fail_closed_guard.errors import GuardExceeded
from fail_closed_guard.resource_budget import PX, Request

from . import px_cohort_scheduler as sched, px_supervisor as sup
from .parallel_dispatch import Deferred, Dispatcher

# Only genuine pre-spawn admission refusals are deferred. Unexpected
# exceptions stop the dispatch loop after draining, retaining raw evidence.
PRELAUNCH = frozenset((
    "lock_unavailable", "global_stop", "parallel_capacity_unavailable",
    "parallel_peer_identity_lost", "parallel_unknown_active_lease",
    "parallel_duplicate_lease", "watchdog_unavailable",
    "resource_profile_unavailable", "watchdog_failed", "watchdog_unbound",
))


def request_key(arm):
    # Opaque canonical output identity, not an assembler preference.
    return "px:" + sched.receipt_id(arm)


def maintenance_requested(supervisor):
    """Respect the existing pool boundary without cancelling live work."""
    return supervisor._stopped() or (supervisor.root / "P1_BOUNDARY_CLAIM").exists()


def prepare_parallel_retry(supervisor, arm, prior, request, fingerprint):
    """Preserve one closed infrastructure attempt under its exact arm lock.

    The caller holds the canonical per-arm lock. Unrelated live claims do
    not matter; a fresh absence proof, matching released lease and exact
    prior receipt must independently prove this arm cannot still write.
    Unavailable proof falls back to the existing exclusive idle boundary.
    """
    from . import px_attempt_retention as retention, px_retry_authorization as authz
    from .px_retention import _observed_dead, arm_output_dir
    from benchmarks.migrate_scratch_archives import _active_fds

    root = supervisor.root
    attempt = prior.get("attempt")
    if (request.key != request_key(arm) or prior.get("outcome") != "failure"
            or prior.get("failure_reason") not in sched.INFRASTRUCTURE_FAILURE_REASONS
            or type(attempt) is not int or not 1 <= attempt < sched.AUTHORIZED_EXTRA_ATTEMPT
            or (attempt == sched.MAX_INFRA_ATTEMPTS and authz.verify(root,arm) is None)):
        return False
    try:
        with resource_pool.locked(root/".global-worker.lock",shared=True,blocking=False):
            claim = resource_pool._path(root,request.key)
            def unchanged():
                return (not maintenance_requested(supervisor)
                        and not claim.exists() and not claim.is_symlink()
                        and sup.eligibility_fingerprint(root,supervisor.registry)==fingerprint
                        and sched.verify_receipt(root,arm)==prior)
            if not unchanged():
                return False
            cid, proof = retention._bound_report(root,prior,retention._reports(root),
                                                  retention._leases(root))
            output = arm_output_dir(root,arm)
            archive = root/"outputs"/"attempts"/(
                arm["tool_id"]+"-"+arm["alias"]+f".attempt-{attempt:03d}")
            for path in (output,archive):
                if path.resolve()!=path or path.is_symlink() or (path.exists()
                        and (not path.is_dir() or _active_fds(path,os.getpid()) is not None)):
                    return False
            if not (output.is_dir() or archive.is_dir()):
                return False
            if not _observed_dead(root,cid) or not unchanged():
                return False
            receipt = sched.receipt_path(root,arm)
            audit = {"schema":"ivanka.px.parallel-retry-preservation.v1",
                     "receipt_id":sched.receipt_id(arm),"attempt":attempt,
                     "receipt_sha256":retention._sha(receipt),"container_id":cid,
                     **proof}
            audit_dir = root/"state"/"parallel-retry-preservation"
            audit_dir.mkdir(exist_ok=True)
            if audit_dir.resolve()!=audit_dir:
                return False
            marker = audit_dir/(hashlib.sha256(request.key.encode()).hexdigest()
                               +f".attempt-{attempt:03d}.json")
            if marker.exists() or marker.is_symlink():
                if retention._read(marker)!=audit:
                    return False
            else:
                resource_pool._create(marker,audit)
            if not unchanged() or not _observed_dead(root,cid):
                return False
            supervisor._preserve_attempt(arm,attempt)
            return True
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,GuardExceeded):
        return False


def execute_arm(supervisor, arm, plan, request, fingerprint):
    root = supervisor.root
    if maintenance_requested(supervisor):
        raise Deferred("maintenance boundary")
    locks = root / "state" / "parallel-arm-locks"
    locks.mkdir(parents=True, exist_ok=True)
    if locks.is_symlink():
        raise ValueError("parallel arm locks must be project-owned")
    lock = locks / (hashlib.sha256(request.key.encode()).hexdigest() + ".lock")
    try:
        with resource_pool.locked(lock, blocking=False):
            if maintenance_requested(supervisor):
                raise Deferred("maintenance boundary")
            # Exact prior infrastructure attempts need preservation under the
            # existing exclusive boundary; never move ambiguous active output.
            prior = sched.verify_receipt(root, arm)
            if prior is not None:
                if (sched._receipt_accepted(prior)
                        and not sched._authorized_retry_available(root,arm,prior)):
                    return "already"
                if (not prepare_parallel_retry(supervisor,arm,prior,request,fingerprint)
                        and not supervisor._prepare_retry(arm,prior,prior.get("attempt",1))):
                    raise Deferred("retry preservation needs exact arm proof or idle boundary")
            with resource_pool.locked(root / ".global-worker.lock",
                                      shared=True, blocking=False):
                if sup.eligibility_fingerprint(root, supervisor.registry) != fingerprint:
                    raise Deferred("registry changed")
                if maintenance_requested(supervisor):
                    raise Deferred("maintenance boundary")
                if sched.verify_receipt(root, arm) != prior:
                    raise Deferred("canonical receipt changed")
                if sched.receipt_id(arm) in plan.get("remap_all_ids", []):
                    if not sched.remap_pending(root, [arm]):
                        return "already"
                completed = []
                outcome = supervisor._run_arm(
                    arm, plan, completed, parallel_request=request,
                    retry_prepared=prior is not None)
                if outcome in ("deferred", "stopped"):
                    raise Deferred(outcome)
                if outcome == "retry":
                    return outcome
                if completed != [sched.receipt_id(arm)]:
                    raise ValueError("parallel arm returned no verified terminal identity")
                # The ordinary terminal runner has already extracted and
                # sealed measurements and applied default-deny retirement.
                # Historical archive tools are explicit migration utilities,
                # never a post-execution storage policy.
                return "finished"
    except GuardExceeded as exc:
        if exc.reason in PRELAUNCH:
            raise Deferred(exc.reason) from exc
        raise


def start_parallel(supervisor, *, dispatch_cls=Dispatcher):
    """Drain on registry/maintenance changes; never cancel an active future.

    Receipts are the authority. A checkpoint is written by this single
    coordinator only, and only after a worker's final publication returns.
    """
    root = supervisor.root
    budget, _digest = resource_pool.read_budget(root)
    from .exploratory_runtime.pilot import RAM_LIMIT
    if budget.arm_memory_bytes != RAM_LIMIT:
        raise ValueError("parallel budget differs from fixed PX container memory")
    if not budget.background_slots:
        raise ValueError("parallel budget has no background slots")
    coordinator = root / ".px-parallel-coordinator.lock"
    with resource_pool.locked(coordinator, blocking=False):
        if maintenance_requested(supervisor):
            return {"status": "stopped", "completed": [], "deferred": []}
        # Legacy immutable readers cannot race the creation of a new index
        # lock at the first parallel writer.
        with sched.receipt_transaction(root, write=True):
            pass
        sup.terminal_recovery.consume_records(root)
        # A host restart can leave durable claims whose exact controller
        # and container have disappeared. Only the independent recovery
        # transaction may retire them, and ambiguous claims still block.
        if any((root / "state" / "parallel-claims").iterdir()):
            try:
                for row in parallel_recovery_sweep.from_registry(root, supervisor.registry):
                    logging.info("parallel PX startup recovery %s", row)
            except (GuardExceeded, OSError, ValueError) as exc:
                logging.warning("parallel PX recovery deferred: %s", exc)
        fingerprint = sup.eligibility_fingerprint(root, supervisor.registry)
        plan = sched.build_plan(supervisor.registry, supervisor.source, root)
        runnable = {t for t in plan["tools"]
                    if sup.verify_handoff(root, supervisor.registry, t)}
        if supervisor.remap_runner is not None and supervisor.remap_runner.ready():
            runnable.add(sched.REMAP_TOOL_ID)
        if not runnable:
            raise sup.HandoffRequired("no verified image-agent handoff")
        if fingerprint != sup.eligibility_fingerprint(root, supervisor.registry):
            return {"status": "replan", "completed": [], "deferred": []}
        pending = {request_key(a): a for a in sched.resume(plan, root)
                   if a["tool_id"] in runnable}
        if not pending:
            return {"status": "idle", "completed": [], "deferred": []}
        profile = ResourceProfile(budget.threads, budget.arm_memory_bytes, True)
        completed, deferred, retry_deferred = [], set(), set()
        draining, status = False, "advanced"

        def execute(req):
            return execute_arm(supervisor, pending[req.key], plan, req, fingerprint)

        with dispatch_cls(budget, execute) as dispatch:
            while pending or dispatch.inflight:
                if maintenance_requested(supervisor):
                    draining, status = True, "stopped"
                elif fingerprint != sup.eligibility_fingerprint(root, supervisor.registry):
                    draining, status = True, "replan"
                if not draining and len(dispatch.inflight) < budget.background_slots:
                    # Already dispatched jobs count toward catch-up planning,
                    # but a refused request remains outstanding. Do not spin
                    # on it until another job finishes, or a fresh cycle.
                    slots = budget.background_slots - len(dispatch.inflight)
                    unavailable = deferred | set(dispatch.inflight)
                    queue = (a for a in sup.balanced_pending(plan, list(pending.values()))
                             if request_key(a) not in unavailable)
                    chosen = dispatch.dispatch(
                        Request(request_key(a), PX, profile)
                        for a in islice(queue, slots))
                    if chosen:
                        logging.info("parallel PX dispatch %s", [r.key for r in chosen])
                if not dispatch.inflight:
                    if draining or not pending:
                        break
                    # A whole pass with no live work returns to s6's bounded
                    # retry loop. It does not relabel a deferred arm.
                    status = "deferred"
                    break
                results = dispatch.collect(timeout=1)
                if not results:
                    continue
                progressed = False
                for req, kind, value in results:
                    if kind == "error":
                        logging.error("parallel PX arm failed outside terminal contract: %s: %r",
                                      req.key, value)
                        draining, status = True, "error"
                    elif kind == "deferred":
                        deferred.add(req.key)
                        logging.info("parallel PX deferred %s: %s", req.key, value)
                    elif value == "retry":
                        deferred.add(req.key)
                        retry_deferred.add(req.key)
                        progressed = True
                    else:
                        arm = pending.pop(req.key)
                        if value == "finished":
                            completed.append(sched.receipt_id(arm))
                        progressed = True
                if progressed:
                    # Defer retries needing the exclusive boundary until
                    # the current batch drains; keep normal catch-up active.
                    deferred = set(retry_deferred)
                    sched.write_checkpoint(root, plan, completed)
        return {"status": status, "completed": completed,
                "deferred": sorted(deferred), "remaining": len(pending)}
