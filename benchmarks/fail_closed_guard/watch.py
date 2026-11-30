"""Prospective bounded userspace watcher over injected snapshots."""
import time

from . import identity, startup, teardown, tree
from .errors import GuardExceeded


def audit_event(path, event):
    import json
    import os
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(event, sort_keys=True) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)


def _result(binding, peak, teardown, teardown_error=None, attestation=None,
            identity_observation=None, disk_observation=None, natural_exit=None):
    result = {"peak_rss": peak, "cid": binding.get("cid"), "teardown": teardown,
               "enforcement": "userspace_observed", "kernel_enforcement": False}
    # Only a caller that actually ran the bound whole-container sampler may
    # supply method/version/scope. Carry them on every exit so a killed arm
    # keeps the same real sampling evidence as a finished one.
    if attestation:
        # Descriptive method/version/scope may be supplied only by a caller
        # that actually ran the sampler, but safety facts are non-negotiable.
        supplied = {key: value for key, value in attestation.items()
                    if key not in ("enforcement", "kernel_enforcement")}
        result.update(supplied)
    result["enforcement"] = "userspace_observed"
    result["kernel_enforcement"] = False
    if teardown_error is not None:
        result["teardown_error"] = teardown_error
    if identity_observation is not None:
        result["identity_observation"] = identity_observation
    if disk_observation is not None:
        result["disk_observation"] = disk_observation
    if natural_exit is not None:
        result["natural_exit"] = natural_exit
    return result


def _valid_proof(proof, cid, strict):
    """Validate teardown evidence before any exit is reported as success.

    Build-mode guards have no container CID (``cid`` is None) and prove an
    exact launcher process group instead; pilots must carry the matching CID.
    """
    if not isinstance(proof, dict):
        return False
    if cid is not None and proof.get("cid") != cid:
        return False
    # A container removed by the watchdog first is reported absent (not
    # removed) by the controller's idempotent stop. Accept that only with an
    # authoritative inspect absence proof; never accept a bare null claim.
    strong_absence = (
        proof.get("fresh_absence_check") is True
        and proof.get("method") in teardown.AUTHORITATIVE_ABSENCE_METHODS
        and isinstance(proof.get("absence_proof"), dict)
        and proof["absence_proof"].get("observed_absent") is True)
    if not (proof.get("container_removed") is True or strong_absence):
        # Build-mode guards have no container; they prove an exact process
        # group was stopped instead.
        if not (cid is None and proof.get("stopped") is True
                and proof.get("process_group") is not None):
            return False
    if proof.get("fresh_absence_check") is False:
        return False
    if strict and proof.get("fresh_absence_check") is not True:
        return False
    return True


def watch_bound(binding, *, limit, wall_seconds, running, snapshot, measure,
                stop, clock=time.monotonic, sleep=time.sleep, audit=None,
                interval=0.5, rss_fn=None, attestation=None, start=None,
                heartbeat=None, disk_path=None, disk_reserve_bytes=None,
                disk_usage=None, strict_proof=False, deadline_utc=None,
                attest_exit=None, rss_retry=0, pilot_inspect=None):
    """Sample a bound container tree; fail closed on any unknown state.

    `stop(cid)` must be CID-only with teardown proof. The watcher never
    signals a PID itself. Every exit path, including wall/disk/identity
    failures and tool exceptions, proves teardown of the exact CID before the
    caller may release its lease. Peak and proof travel with a fail-closed
    exception so a killed arm still carries its real measurement.

    Founder Intent 018 removed available-space admission/gating from benchmark
    execution paths. disk_path/disk_reserve_bytes/disk_usage are accepted for
    compatibility and ignored.

    `strict_proof` requires an explicit fresh absence check on teardown; the
    P1 adapter enables it, while legacy injected stop doubles keep their older
    shape.

    `attest_exit` is the only accepted evidence of natural completion for a
    bound pilot: it must prove the exact CID absent and supply a real launcher
    result. A missing ``/proc`` PID or a launcher poll that merely stopped
    reporting liveness is never enough. Without it a caller keeps the legacy
    exit behaviour.

    `rss_retry` allows only bounded fresh /proc resamples after a build-only
    sampler reports measurement_unavailable. It never extends the wall budget,
    never skips a live or unreadable member, and never accepts an identity
    change. A retry that still cannot prove a full sample re-raises fail-closed.

    For a stable pilot, pilot_inspect brackets a bounded fresh whole-tree
    sample with exact-CID inspection. A known changed identity never retries.
    """
    del disk_path, disk_reserve_bytes, disk_usage
    if limit <= 0 or wall_seconds <= 0 or interval <= 0:
        raise GuardExceeded("invalid_config")
    start = clock() if start is None else start
    peak = None
    teardown = None
    stopped = False
    stop_attempted = False
    last_identity = None
    natural_exit = None
    disk_observation = None
    rss_retries_used = 0
    cid = binding.get("cid")

    def deadline_expired():
        if clock() - start >= wall_seconds:
            return True
        return deadline_utc is not None and time.time() >= deadline_utc

    def attest_before_success():
        # The watcher's own budget also governs natural-exit attestation,
        # including the post-loop path where the arm's loop already ended.
        # A probe that crosses the deadline must fail closed, never complete.
        if deadline_expired():
            raise GuardExceeded("wall_limit")
        evidence = attest_exit()
        if deadline_expired():
            raise GuardExceeded("wall_limit")
        return evidence

    def sample_pilot(table):
        pid = startup.locate(binding, table, bound_pid=binding.get("pid"))
        group = tree.members(table, pid, binding["fingerprint"])
        return group, tree.rss_bytes(table, group)

    def retry_pilot_sample(initial, table):
        """Only complete fresh samples of the exact same live CID can recover."""
        nonlocal rss_retries_used, last_identity
        pid = binding.get("pid")
        record = table.get(pid)
        # A present, complete but changed identity is a real breach.
        if initial.reason == "identity_lost" and record is not None:
            raise initial
        last = initial
        for _ in range(3):
            if deadline_expired():
                raise GuardExceeded("wall_limit")
            live = pilot_inspect()
            if live is None:
                return None  # the caller must prove natural completion
            if live != pid:
                raise GuardExceeded("identity_lost")
            if deadline_expired():
                raise GuardExceeded("wall_limit")
            try:
                fresh = snapshot()
            except (OSError, StopIteration):
                raise last
            rss_retries_used += 1
            try:
                group, used = sample_pilot(fresh)
            except GuardExceeded as exc:
                if exc.reason == "identity_lost" and fresh.get(pid) is not None:
                    raise
                if exc.reason not in ("identity_lost", "measurement_unavailable"):
                    raise
                last = exc
                continue
            # A second authoritative inspection brackets the complete sample.
            live = pilot_inspect()
            if deadline_expired():
                raise GuardExceeded("wall_limit")
            if live is None:
                return None
            if live != pid:
                raise GuardExceeded("identity_lost")
            last_identity = startup.observation(binding, fresh)
            return group, used
        raise last

    def collect(exc):
        """Attach evidence to a fail-closed exception before it escapes."""
        exc.peak_rss = peak
        exc.identity_observation = last_identity
        exc.guard_result = _result(
            binding, peak, teardown, teardown_error=exc.teardown_error,
            attestation=attestation, identity_observation=last_identity,
            disk_observation=disk_observation, natural_exit=natural_exit)
        if teardown is not None:
            exc.teardown = teardown
        if rss_retries_used:
            exc.guard_result["rss_resnapshot_retries"] = rss_retries_used
        if exc.measurement_detail is not None:
            exc.guard_result["measurement_detail"] = exc.measurement_detail
        return exc

    def stop_once():
        nonlocal teardown, stopped, stop_attempted
        if stopped:
            return teardown
        stop_attempted = True
        try:
            proof = stop(cid)
        except Exception as exc:
            raise GuardExceeded("teardown_unverified",
                                teardown_error=str(exc)[:320]) from exc
        if not _valid_proof(proof, cid, strict_proof):
            raise GuardExceeded("teardown_unverified", teardown=proof,
                                teardown_error="invalid_proof_shape")
        teardown = proof
        stopped = True
        return proof

    def fail_close(exc):
        """Ensure exact teardown happened (or record why it could not)."""
        if not stopped and not stop_attempted:
            try:
                exc.teardown = stop_once()
            except GuardExceeded as stop_exc:
                exc.teardown = stop_exc.teardown
                exc.teardown_error = stop_exc.teardown_error
        return collect(exc)

    try:
        while running():
            if clock() - start >= wall_seconds:
                raise GuardExceeded("wall_limit")
            if deadline_utc is not None and time.time() >= deadline_utc:
                # Absolute epoch deadline survives a harness/monotonic clock
                # restart; a crashed controller cannot grant itself new time.
                raise GuardExceeded("wall_limit")
            table = snapshot()
            if binding.get("stable"):
                observation = startup.observation(binding, table)
                # Keep the last *live* observation. A vanished PID is a
                # sampling event, not an identity that can attest completion.
                if observation["observed"]["present"]:
                    last_identity = observation
            try:
                if rss_fn is None:
                    if binding.get("stable"):
                        # A normal exec changes cmdline but not starttime/ns.
                        pid = startup.locate(binding, table,
                                             bound_pid=binding.get("pid"))
                    else:
                        pid = identity.locate(binding["fingerprint"], table,
                                              bound_pid=binding.get("pid"))
                    group = tree.members(table, pid, binding["fingerprint"])
                    used = tree.rss_bytes(table, group)
                else:
                    group = []
                    used = rss_fn(table, binding)
            except GuardExceeded as exc:
                if (pilot_inspect is not None and binding.get("stable")
                        and rss_fn is None and attest_exit is not None
                        and exc.reason in ("measurement_unavailable", "identity_lost")):
                    sampled = retry_pilot_sample(exc, table)
                    if sampled is None:
                        natural_exit = attest_before_success()
                        break
                    group, used = sampled
                elif (exc.reason == "measurement_unavailable"
                        and rss_retry > 0 and rss_fn is not None
                        and running() and not deadline_expired()):
                    detail = exc.measurement_detail or {}
                    retried = 0
                    last_detail = detail
                    resolved = False
                    while retried < rss_retry:
                        if deadline_expired() or not running():
                            break
                        table = snapshot()
                        try:
                            sampled = rss_fn(table, binding)
                        except GuardExceeded as retry_exc:
                            if retry_exc.reason != "measurement_unavailable":
                                raise
                            last_detail = retry_exc.measurement_detail or {}
                            retried += 1
                        else:
                            used = sampled
                            rss_retries_used += retried + 1
                            resolved = True
                            break
                    if not resolved:
                        rss_retries_used += retried
                        raise GuardExceeded(
                            "measurement_unavailable",
                            measurement_detail=dict(
                                last_detail, scope=detail.get("scope", "member"),
                                resnapshot_exhausted=True, retries=retried))
                else:
                    if exc.reason in ("identity_lost", "measurement_unavailable"):
                        if attest_exit is not None:
                            # An unreadable or vanished /proc record says nothing
                            # about the bound container. Only exact-CID absence
                            # plus a real launcher result may end the arm; a live
                            # CID or an unusable inspection keeps this fail-closed.
                            natural_exit = attest_before_success()
                            break
                        # Legacy callers still accept a launcher that stopped
                        # reporting liveness; pilots must use attest_exit.
                        if not running():
                            break
                    raise
            peak = used if peak is None else max(peak, used)
            if used > limit:
                event = {"schema": "ivanka.fail-closed-guard.v1",
                         "reason": "observed_rss_limit", "cid": cid,
                         "rss_tree_bytes": used, "members": len(group),
                         "kernel_enforcement": False}
                if audit is not None:
                    audit(event)
                stop_once()
                raise GuardExceeded("observed_rss_limit")
            try:
                if measure() is None:
                    raise GuardExceeded("measurement_unavailable")
            except GuardExceeded:
                raise
            except Exception as exc:
                raise GuardExceeded("measurement_unavailable") from exc
            if heartbeat is not None:
                heartbeat()
            sleep(interval)
        # Falling out of the loop only means the launcher stopped reporting
        # liveness. For a bound pilot the exact CID must still be attested.
        if attest_exit is not None and natural_exit is None:
            natural_exit = attest_before_success()
    except GuardExceeded as exc:
        raise fail_close(exc)
    except Exception as exc:
        raise fail_close(GuardExceeded("measurement_unavailable")) from exc

    # A monitor that merely observes the launcher exit has not torn anything
    # down. Stop and prove the exact bound resource before reporting success.
    try:
        stop_once()
    except GuardExceeded as exc:
        raise collect(exc)
    result = _result(binding, peak, teardown, attestation=attestation,
                     identity_observation=last_identity,
                     disk_observation=disk_observation,
                     natural_exit=natural_exit)
    if rss_retries_used:
        result["rss_resnapshot_retries"] = rss_retries_used
    return result
