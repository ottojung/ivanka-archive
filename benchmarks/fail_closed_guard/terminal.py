"""Explicit terminal outcomes and safe recovery of one-shot STOP reservations.

A one-shot wrapper can reach a terminal state after it armed an owner-bound
STOP but before any worker acquired a lease.  The 05:27 P1 run did exactly
that: the wrapper pre-created the evidence directory, the frozen launcher
refused to reuse it, and the STOP stayed armed with zero active leases until
an operator retired it by hand.  The 05:35 retry1 failure left the same idle
reservation after reconciliation.  An idle STOP blocks the existing persistent
scheduler from admitting any peer, so it is a liveness failure, not evidence
of ongoing ownership.

This module turns that end state into an explicit, durable terminal outcome
and gives the scheduler a guard-native recovery path:

* a terminal record is bound to one owner and one slot and is written durably;
* :func:`recover` retires the owner-bound STOP only after proving zero active
  leases under the exclusive worker lock, keeping a backed-up, append-only
  audit in the lease journal;
* a busy lock, a still-active lease, a foreign owner, a symlink/absent STOP, a
  changed STOP, a corrupt journal or a malformed terminal record all fail
  closed and leave the STOP armed.

It is a recovery primitive for the existing persistent scheduler, not a
second scheduler.  It never spawns work, edits receipts or checkpoints, claims
a lease, relaxes identity/PGID/RSS proof, or creates a competing owner.  A
still-active lease is left to the owner and the existing ``lease.reconcile``
path; this module does not duplicate that proof.
"""
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path

from . import lease
from .errors import GuardExceeded

SCHEMA = "ivanka.stop.terminal.v1"
AUDIT_EVENT = "stop_terminal_retired"
OUTCOMES = ("success", "failure")
STOP_NAME = "STOP"
LOCK_NAME = ".global-worker.lock"
TERMINAL_DIR = "terminal"

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_SLOT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_OWNER_MAX = 200
_REASON_MAX = 500


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(obj):
    """Digest of the canonical terminal record bytes."""
    return hashlib.sha256(_canonical(obj)).hexdigest()


def _text(value, name, maximum):
    if not isinstance(value, str) or not value or "\n" in value or "\r" in value:
        raise GuardExceeded("terminal_invalid")
    if len(value) > maximum:
        raise GuardExceeded("terminal_invalid")
    return value


def terminal(owner, slot, outcome, *, reason=None, evidence=None, at_utc=None):
    """Build one explicit terminal record for a one-shot invocation.

    ``reason`` is required for a classified failure and forbidden for success,
    so an ambiguous exit can never be recorded as a clean terminal outcome.
    ``evidence`` maps short names to 64-hex digests of preserved artifacts; it
    never contains artifact bytes or paths that could be rewritten later.
    """
    owner = _text(owner, "owner", _OWNER_MAX)
    if not isinstance(slot, str) or not _SLOT.fullmatch(slot):
        raise GuardExceeded("terminal_invalid")
    if outcome not in OUTCOMES:
        raise GuardExceeded("terminal_invalid")
    if outcome == "failure":
        reason = _text(reason, "reason", _REASON_MAX)
    elif reason is not None:
        raise GuardExceeded("terminal_invalid")
    if evidence is not None:
        if not isinstance(evidence, dict) or len(evidence) > 32:
            raise GuardExceeded("terminal_invalid")
        clean = {}
        for name, value in evidence.items():
            if not isinstance(name, str) or not _SLOT.fullmatch(name):
                raise GuardExceeded("terminal_invalid")
            if not isinstance(value, str) or not _HEX64.fullmatch(value):
                raise GuardExceeded("terminal_invalid")
            clean[name] = value
        evidence = clean
    if at_utc is not None and (isinstance(at_utc, bool)
                               or not isinstance(at_utc, (int, float))
                               or at_utc < 0):
        raise GuardExceeded("terminal_invalid")
    return {"schema": SCHEMA, "terminal": True, "owner": owner, "slot": slot,
            "outcome": outcome, "reason": reason,
            "evidence": evidence if evidence is not None else {},
            "at_utc": float(at_utc) if at_utc is not None else time.time()}


def validate(record):
    """Validate a terminal record without trusting the caller's identity."""
    if not isinstance(record, dict) or record.get("schema") != SCHEMA \
            or record.get("terminal") is not True:
        raise GuardExceeded("terminal_invalid")
    owner = _text(record.get("owner"), "owner", _OWNER_MAX)
    if not isinstance(record.get("slot"), str) \
            or not _SLOT.fullmatch(record["slot"]):
        raise GuardExceeded("terminal_invalid")
    if record.get("outcome") not in OUTCOMES:
        raise GuardExceeded("terminal_invalid")
    if record["outcome"] == "failure":
        _text(record.get("reason"), "reason", _REASON_MAX)
    elif record.get("reason") is not None:
        raise GuardExceeded("terminal_invalid")
    evidence = record.get("evidence")
    if not isinstance(evidence, dict) or len(evidence) > 32:
        raise GuardExceeded("terminal_invalid")
    for name, value in evidence.items():
        if not isinstance(name, str) or not _SLOT.fullmatch(name) \
                or not isinstance(value, str) or not _HEX64.fullmatch(value):
            raise GuardExceeded("terminal_invalid")
    at = record.get("at_utc")
    if isinstance(at, bool) or not isinstance(at, (int, float)) or at < 0:
        raise GuardExceeded("terminal_invalid")
    bound = record.get("terminal_sha256")
    if bound is not None:
        bare = {key: value for key, value in record.items()
                if key != "terminal_sha256"}
        if not isinstance(bound, str) or not _HEX64.fullmatch(bound) \
                or digest(bare) != bound:
            raise GuardExceeded("terminal_record_tampered")
    return record


def record_path(root, slot):
    """Project-owned durable path, never a caller-controlled traversal."""
    if not isinstance(slot, str) or not _SLOT.fullmatch(slot):
        raise GuardExceeded("terminal_invalid")
    return Path(root) / "state" / TERMINAL_DIR / (slot + ".json")


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_terminal(root, record):
    """Persist one terminal record; an identical replay is idempotent."""
    record = validate(record)
    bare = dict(record)
    bare.pop("terminal_sha256", None)
    bound = digest(bare)
    payload = _canonical(dict(bare, terminal_sha256=bound)) + b"\n"
    path = record_path(root, bare["slot"])
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != payload:
            raise GuardExceeded("terminal_record_conflict") from None
        return path, bound
    with os.fdopen(fd, "wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    _fsync_dir(path.parent)
    return path, bound


def read_terminal(root, slot):
    """Return ``(record, terminal_sha256)``, failing closed on tamper."""
    path = record_path(root, slot)
    if path.is_symlink() or not path.is_file():
        raise GuardExceeded("terminal_unavailable")
    try:
        record = json.loads(path.read_bytes())
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise GuardExceeded("terminal_unreadable") from exc
    validate(record)
    return record, record["terminal_sha256"]


def _active(root):
    try:
        table = lease.events(root)
    except (OSError, ValueError, TypeError, GuardExceeded) as exc:
        raise GuardExceeded("journal_unreadable") from exc
    return [event for event in table
            if event.get("state") not in lease.CLOSED]


def _consumed(root, terminal_sha256):
    """Return the audit for this terminal outcome, if it was already retired."""
    try:
        table = lease.events(root)
    except (OSError, ValueError, TypeError, GuardExceeded) as exc:
        raise GuardExceeded("journal_unreadable") from exc
    prior = None
    for event in table:
        if (event.get("event") == AUDIT_EVENT
                and event.get("terminal_sha256") == terminal_sha256):
            prior = event
    return prior


def _stop_token(path):
    if path.is_symlink() or not path.is_file():
        raise GuardExceeded("stop_absent")
    try:
        return path.read_text().strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise GuardExceeded("stop_unreadable") from exc


def recover(root, *, owner, slot, lock_path=None, backup_dir=None, at_utc=None):
    """Retire a terminal, zero-lease STOP reservation under the worker lock.

    The caller must have reconciled any active lease through the existing
    guard-native path first; this function deliberately refuses to touch a
    live reservation.  On success it returns the append-only audit event.
    """
    owner = _text(owner, "owner", _OWNER_MAX)
    record, bound = read_terminal(root, slot)
    if record["owner"] != owner:
        raise GuardExceeded("terminal_owner_mismatch")
    if record["outcome"] not in OUTCOMES:
        raise GuardExceeded("terminal_invalid")

    stop_path = Path(root) / STOP_NAME
    prior = _consumed(root, bound)
    if prior is not None:
        if not stop_path.exists() and not stop_path.is_symlink():
            return prior
        # The same terminal outcome cannot retire a reservation that was
        # armed again afterwards; that is a new owner decision.
        raise GuardExceeded("terminal_recovery_ambiguous")

    if _stop_token(stop_path) != owner:
        raise GuardExceeded("stop_owner_unauthorized")
    if _active(root):
        raise GuardExceeded("lease_active")

    lock = Path(lock_path) if lock_path is not None else Path(root) / LOCK_NAME
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a+") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise GuardExceeded("reservation_lock_busy") from exc
        try:
            if _stop_token(stop_path) != owner:
                raise GuardExceeded("stop_changed_under_lock")
            if _active(root):
                raise GuardExceeded("lease_active_under_lock")

            stop_bytes = stop_path.read_bytes()
            stop_sha = hashlib.sha256(stop_bytes).hexdigest()
            backup = Path(backup_dir) if backup_dir is not None else stop_path.parent
            backup = backup / ("STOP.terminal-" + bound[:16] + ".bak")
            if backup.exists() or backup.is_symlink():
                raise GuardExceeded("backup_exists")
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(stop_bytes)
                stream.flush()
                os.fsync(stream.fileno())

            audit = {"schema": lease.SCHEMA, "event": AUDIT_EVENT,
                     "owner": owner, "slot": slot,
                     "outcome": record["outcome"], "reason": record["reason"],
                     "terminal_sha256": bound, "stop_sha256": stop_sha,
                     "backup": str(backup),
                     "backup_sha256": hashlib.sha256(stop_bytes).hexdigest(),
                     "at_utc": float(at_utc) if at_utc is not None else time.time()}
            # Audit before unlink: if the append fails the STOP stays armed.
            lease.append(root, audit)
            stop_path.unlink()
            _fsync_dir(stop_path.parent)
            return audit
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def require_fresh_output(path):
    """Return an output path only when it is absent; never create it.

    The 0454 one-shot wrapper pre-created its evidence directory and the
    frozen launcher refused to reuse it.  Preparing a slot must therefore
    leave ``--out`` non-existent and still fail closed if it already exists.
    """
    target = Path(path)
    if not str(target) or target.exists() or target.is_symlink():
        raise GuardExceeded("output_exists")
    return target
