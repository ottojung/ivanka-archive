"""Minimal integration contract between the watchdog, PX admission and P1.

These helpers are wired into the live launch, admission and receipt paths:
``launch.operate`` calls ``require_supported_mode`` before spawn, armed
admission uses ``require_watchdog_readiness`` to bind the watchdog's store and
a live kernel identity, and every final state passes through
``downgrade_on_watchdog_teardown`` before a receipt is written. The remaining
open item is deployment (s6 install, ``WATCHDOG_ARMED`` and operator arming),
which stays an explicit operator action; see
docs/bench/watchdog-p1-natural-exit-integration-20261126.md.
"""
import json
import math
import re
import time
from pathlib import Path

from . import heartbeat, lease, watchdog
from .errors import GuardExceeded

# Pilot arms bind an exact CID. COPY-only and generic builds bind the exact
# session-leader process group before spawn and are supervised by the same
# watchdog; arbitrary/unbound modes stay refused.
SUPPORTED_MODES = ("pilot", "copy_overlay", "build")
SHA64 = re.compile(r"[0-9a-f]{64}\Z")


def require_supported_event(event):
    """Validate an active lease before armed admission.

    A generic build is supervised only when it carries the durable exact-group
    binding: leader PID == PGID, a full three-part kernel fingerprint, the
    pinned graphroot and the digest of that graphroot's storage.conf. A
    committed pre-spawn ``group_bound`` lease with no binding yet is pending,
    not legacy unbound; the observer enforces a bounded grace and a live exact
    controller before it can remain an active lease.
    """
    mode = event.get("mode")
    require_supported_mode(mode)
    if mode != "build":
        return
    group_bound = event.get("group_bound") is True
    pid, pgid = event.get("pid"), event.get("pgid")
    finger = event.get("fingerprint")
    graphroot = event.get("graphroot")
    digest = event.get("storage_conf_sha256")
    has_binding = any(value is not None
                      for value in (pgid, finger, graphroot, digest))
    if not has_binding:
        if group_bound:
            return  # pending exact-group bind, bounded by the observer
        raise GuardExceeded("watchdog_unsupported_mode")
    if (not group_bound
            or not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0
            or pgid != pid
            or not isinstance(finger, (list, tuple)) or len(finger) != 3
            or not isinstance(finger[0], int) or isinstance(finger[0], bool)
            or finger[0] <= 0
            or not isinstance(finger[1], int) or isinstance(finger[1], bool)
            or finger[1] <= 0
            or not isinstance(finger[2], str) or not finger[2]
            or not isinstance(graphroot, str) or not graphroot
            or not isinstance(digest, str) or not SHA64.fullmatch(digest)):
        raise GuardExceeded("watchdog_unsupported_mode")


def is_bound(path, graphroot):
    """True only when an ALIVE record names this exact watchdog store.

    The launcher does not necessarily inherit the s6 service environment, so
    the durable availability record is the authoritative signal that the
    independent observer is armed for this project.
    """
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        return False
    try:
        record = json.loads(source.read_text())
    except (OSError, ValueError):
        return False
    return (isinstance(record, dict)
            and record.get("schema") == heartbeat.ALIVE_SCHEMA
            and record.get("graphroot") == str(graphroot))


def require_watchdog_readiness(path, *, graphroot, wall=None, max_age=None,
                               snapshot=None):
    """Adapt a genuine watchdog ALIVE record to the PR505 readiness contract.

    Unlike raw `heartbeat.read_alive`, this binds readiness to the watchdog's
    own store namespace and to a live kernel task, so a stale record from a
    foreign graphroot or a reused PID cannot unblock admission.
    """
    clock = wall or time.time
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise GuardExceeded("watchdog_unavailable")
    try:
        record = json.loads(source.read_text())
    except (OSError, ValueError) as exc:
        raise GuardExceeded("watchdog_unavailable") from exc
    if isinstance(record, dict) and record.get("schema") == heartbeat.WITHDRAWN_SCHEMA:
        # The watchdog observed its own failed state; admission stays blocked
        # until a clean observation replaces this marker with a live record.
        raise GuardExceeded("watchdog_failed")
    if (not isinstance(record, dict)
            or record.get("schema") != heartbeat.ALIVE_SCHEMA
            or record.get("graphroot") != str(graphroot)):
        raise GuardExceeded("watchdog_unbound")
    at = record.get("at_utc")
    if not isinstance(at, (int, float)) or not math.isfinite(at):
        raise GuardExceeded("watchdog_unavailable")
    age = clock() - at
    if age < 0 or not math.isfinite(age) or age > (max_age or heartbeat.ALIVE_MAX_AGE):
        raise GuardExceeded("watchdog_unavailable")
    pid, finger = record.get("pid"), record.get("fingerprint")
    if (not isinstance(pid, int) or pid <= 0
            or not isinstance(finger, list) or len(finger) != 2
            or not all(isinstance(value, int) and value > 0 for value in finger)):
        raise GuardExceeded("watchdog_unbound")
    if snapshot is not None:
        observed = snapshot().get(pid)
        if (observed is None
                or (observed.get("starttime"), observed.get("pid_ns")) != tuple(finger)):
            raise GuardExceeded("watchdog_unavailable")
    return {"source": str(source), "ready": True, "identity_bound": True,
            "pid_ns": finger[1], "starttime": finger[0],
            "schema": record["schema"]}


def durable_deadline(root, ident, wall_seconds):
    """Return the original lease deadline, never a restarted clock reading."""
    if wall_seconds <= 0:
        raise GuardExceeded("invalid_config")
    start = lease.acquisition_start(root, ident)
    if not isinstance(start, (int, float)) or not math.isfinite(start):
        raise GuardExceeded("invalid_lease")
    return start + min(wall_seconds, watchdog.DEFAULT_WALL_SECONDS)


def require_supported_mode(mode):
    """Fail closed for modes the independent watchdog cannot supervise.

    ``build`` is admitted only because ``launch.operate`` binds the launcher
    to its exact process group before the operator can release the arm; an
    unbound generic build lease still fails closed in watchdog.bound_from_lease.
    """
    if mode not in SUPPORTED_MODES:
        raise GuardExceeded("watchdog_unsupported_mode")


def downgrade_on_watchdog_teardown(root, ident, state):
    """A watchdog fail-closed teardown can never become a finished receipt."""
    events = [event for event in watchdog.read_evidence(root)
              if event.get("worker") == str(ident)
              and event.get("result") == "fail_closed"
              and event.get("action") == "teardown"]
    if not events:
        return state
    updated = dict(state)
    if updated.get("status") == "finished":
        updated["status"] = "failed"
        updated["reason"] = "watchdog_fail_closed"
    updated["watchdog_evidence"] = {
        "path": str(watchdog.evidence_path(root)),
        "events": [event.get("reason") for event in events]}
    return updated
