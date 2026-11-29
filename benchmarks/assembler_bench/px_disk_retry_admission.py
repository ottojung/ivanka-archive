"""PX retry admission is identity-bound, never capacity-driven.

A failed arm may be retried only while the reviewed registry/baseline binding
and exclusive worker admission still verify. Available filesystem bytes are
never queried: an actual I/O error (including ENOSPC) stays in the terminal
receipt, and the one-shot retry authorization governs retrying after
remediation. This module reads admission evidence and writes deferral records
only for binding failures; it never launches a process or edits a PX receipt,
index, checkpoint or registry.
"""
import json
from pathlib import Path

from . import px_cohort_scheduler as sched

SCHEMA = "ivanka.px.disk-retry-deferred.v1"
ADMISSION_SCHEMA = "ivanka.px.disk-retry-admission.v1"
DEFAULT_EXTRA_BYTES = 1024**3
_IDENTITY = ("tool_id", "cohort", "alias", "input_sha256", "source_commit",
             "adapter_commit", "image_sha256")


def proposed_reservation(reserve_bytes, extra_bytes=DEFAULT_EXTRA_BYTES):
    """Keep the base reservation; retries never add filesystem headroom."""
    if (isinstance(reserve_bytes, bool) or not isinstance(reserve_bytes, int)
            or not sched.MIN_RESERVE <= reserve_bytes <= sched.MAX_RESERVE):
        raise ValueError("PX base reservation must be 1-4 GiB")
    if (isinstance(extra_bytes, bool) or not isinstance(extra_bytes, int)
            or extra_bytes < 1):
        raise ValueError("retry admission needs a positive extra-byte contract")
    return reserve_bytes


def retry_reservation_or_reason(reserve_bytes, extra_bytes=DEFAULT_EXTRA_BYTES):
    """Validate the bound reservation; no larger reservation is proposed."""
    try:
        return proposed_reservation(reserve_bytes, extra_bytes), None
    except ValueError as exc:
        return None, str(exc)


def deferred_path(root, arm):
    """Durable, arm-scoped record; never reuses a case receipt path."""
    return (Path(root) / "deferred" / (sched.receipt_id(arm) + ".json"))


def evaluate(registry, baseline, root, reserve_bytes, *,
             extra_bytes=DEFAULT_EXTRA_BYTES):
    """Admit a retry only when the binding and worker admission still verify.

    A failed identity check is recorded as durable deferred state and leaves
    the original terminal receipt, its index entry, the checkpoint and the
    retry authorization untouched.
    """
    proposed, reason = retry_reservation_or_reason(reserve_bytes, extra_bytes)
    decision = {
        "schema": ADMISSION_SCHEMA,
        "action": "defer",
        "base_reservation_bytes": reserve_bytes,
        "extra_headroom_bytes": 0,
        "proposed_reservation_bytes": proposed,
        "reason": reason or "binding_unverified",
    }
    if proposed is None:
        return decision
    if not isinstance(baseline, dict):
        baseline = json.loads(Path(baseline).read_text())
    try:
        sched.admit_arm(registry, baseline, root, proposed)
    except ValueError as exc:
        decision["reason"] = str(exc)
    else:
        decision.update(action="retry", reason="binding_verified",
                        admitted_reservation_bytes=proposed)
    return decision


def _same_deferral(existing, payload):
    identity = (*_IDENTITY, "attempt", "failure_reason", "schema")
    return all(existing.get(key) == payload.get(key) for key in identity)


def record_deferred(root, arm, decision, *, prior):
    """Persist durable, append-only deferral evidence for one failed arm.

    Repeated deferrals of the same armed failure keep earlier decisions: changed
    reasons are appended to ``history`` and the latest decision is exposed at
    ``decision``. Contradictory identity is rejected.
    """
    if not isinstance(decision, dict) or decision.get("action") != "defer":
        raise ValueError("only a deferred decision is recordable")
    if (not isinstance(prior, dict) or prior.get("outcome") != "failure"
            or prior.get("failure_reason") != "disk_stop"):
        raise ValueError("only a disk_stop failure can be deferred")
    payload = {"schema": SCHEMA,
               **{key: arm[key] for key in _IDENTITY},
               "attempt": prior["attempt"], "failure_reason": "disk_stop",
               "decision": decision, "history": [decision]}
    path = deferred_path(root, arm)
    if path.exists():
        existing = json.loads(path.read_bytes())
        if not _same_deferral(existing, payload):
            raise ValueError("deferred PX state changed for this arm")
        history = existing.get("history")
        if not isinstance(history, list) or not history:
            history = [existing["decision"]]
        if history[-1] != decision:
            history = [*history, decision]
        payload["history"] = history
        blob = (json.dumps(payload, sort_keys=True, separators=(",", ":"))
                + "\n").encode()
        if path.read_bytes() != blob:
            sched._atomic_write(path, blob)
        return path
    blob = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()
    sched._atomic_write(path, blob)
    return path
