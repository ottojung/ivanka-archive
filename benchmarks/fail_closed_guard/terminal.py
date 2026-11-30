"""One durable terminal record per unique STOP reservation.

The producer (launcher/case wrapper) arms the exact-owner STOP as before and
creates ONE record holding a unique nonce and the exact STOP digest. At the
case/campaign boundary it writes the outcome into that same record. The
consumer (existing persistent supervisor, at its normal loop boundary) uses
the existing lease journal and worker lock: only CURRENT leases matter, and
an idle STOP whose digest still matches the newest record for that owner is
retired with a backup and one append-only audit. An older record can never
retire a newer reservation, and no parallel reservation history is kept.
"""
import argparse
import fcntl
import hashlib
import json
import os
import secrets
import time
from pathlib import Path

from . import lease, stop
from .errors import GuardExceeded

SCHEMA = "ivanka.stop.terminal.v1"
AUDIT_EVENT = "stop_terminal_retired"
STOP_NAME = "STOP"
LOCK_NAME = ".global-worker.lock"
DIR = "terminal"
CURRENT = "current.json"
OUTCOMES = ("success", "failure")


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def _dir(root):
    return Path(root) / "state" / DIR


def _path(root, nonce):
    if not isinstance(nonce, str) or len(nonce) != 32 \
            or any(char not in "0123456789abcdef" for char in nonce):
        raise GuardExceeded("record_invalid")
    return _dir(root) / (nonce + ".json")


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read(root, nonce):
    path = _path(root, nonce)
    if path.is_symlink() or not path.is_file():
        raise GuardExceeded("record_unavailable")
    try:
        record = json.loads(path.read_bytes())
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise GuardExceeded("record_unreadable") from exc
    if (not isinstance(record, dict) or record.get("schema") != SCHEMA
            or record.get("nonce") != nonce
            or not isinstance(record.get("owner"), str) or not record["owner"]
            or not isinstance(record.get("stop_sha256"), str)
            or len(record["stop_sha256"]) != 64
            or record.get("outcome") not in (None,) + OUTCOMES
            or isinstance(record.get("armed_at"), bool)
            or not isinstance(record.get("armed_at"), (int, float))):
        raise GuardExceeded("record_invalid")
    if record["outcome"] == "failure" and not record.get("reason"):
        raise GuardExceeded("record_invalid")
    return record


def records(root):
    """All records, oldest armed first; one or none per active reservation."""
    directory = _dir(root)
    if directory.is_symlink() or not directory.is_dir():
        return []
    return sorted((read(root, path.stem) for path in directory.glob("*.json")
                   if path.name != CURRENT),
                  key=lambda record: record["armed_at"])


def current(root):
    """The single atomic pointer to the CURRENT reservation (no history scan)."""
    path = _dir(root) / CURRENT
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise GuardExceeded("record_unreadable") from exc
    if (not isinstance(data, dict)
            or not isinstance(data.get("nonce"), str)
            or len(data["nonce"]) != 32):
        raise GuardExceeded("record_invalid")
    return data


def arm(root, owner, *, slot=None, stop_path=None):
    """Producer: arm STOP and bind one unique reservation under ONE lock."""
    if not isinstance(owner, str) or not owner or "\n" in owner:
        raise GuardExceeded("record_invalid")
    path = Path(stop_path) if stop_path is not None else Path(root) / STOP_NAME
    lock = Path(root) / LOCK_NAME
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            # Exact-owner STOP bytes stay compatible with every existing
            # parser; the unique identity is the nonce bound to those bytes
            # and published atomically under this same lock.
            stop.arm(path, owner)
            if path.is_symlink() or not path.is_file():
                raise GuardExceeded("stop_absent")
            nonce = secrets.token_hex(16)
            record = {"schema": SCHEMA, "nonce": nonce, "owner": owner,
                      "slot": slot, "stop_sha256": hashlib.sha256(
                          path.read_bytes()).hexdigest(),
                      "outcome": None, "reason": None, "armed_at": time.time()}
            target = _path(root, nonce)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError as exc:
                raise GuardExceeded("record_conflict") from exc
            with os.fdopen(fd, "wb") as stream:
                stream.write(_canonical(record) + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
            pointer = _dir(root) / CURRENT
            tmp = pointer.with_suffix(".tmp." + nonce)
            with tmp.open("wb") as stream:
                stream.write(_canonical(record) + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, pointer)
            _fsync_dir(pointer.parent)
            return record
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def terminal(root, nonce, outcome, *, reason=None, evidence=None):
    """Producer at the case boundary: complete the SAME record with a verdict."""
    record = read(root, nonce)
    if outcome not in OUTCOMES:
        raise GuardExceeded("record_invalid")
    if outcome == "failure" and not isinstance(reason, str):
        raise GuardExceeded("record_invalid")
    if record["outcome"] is not None:
        if record["outcome"] == outcome and record.get("reason") == reason:
            return record
        raise GuardExceeded("record_conflict")
    record.update({"outcome": outcome, "reason": reason,
                   "evidence": evidence or {}, "terminal_at": time.time()})
    path = _path(root, nonce)
    tmp = path.with_suffix(".tmp." + nonce)
    with tmp.open("wb") as stream:
        stream.write(_canonical(record) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)
    return record


def _active(root):
    """Thousands of historical active/released rows are evidence, not state."""
    try:
        table = lease.events(root)
    except (OSError, ValueError, TypeError, GuardExceeded) as exc:
        raise GuardExceeded("journal_unreadable") from exc
    return [event for event in lease.latest(table).values()
            if event.get("state") not in lease.CLOSED]


def _recheck_under_lock(root, nonce, owner, stop_path):
    """Re-read EVERY identity decision after acquiring the one worker lock."""
    record = read(root, nonce)
    if record["owner"] != owner or record["outcome"] is None:
        raise GuardExceeded("record_mismatch")
    holder = current(root)
    if holder is None or holder.get("nonce") != nonce \
            or holder.get("owner") != owner:
        raise GuardExceeded("record_superseded")
    if stop_path.is_symlink() or not stop_path.is_file() \
            or stop_path.read_text().strip() != owner:
        raise GuardExceeded("stop_owner_unauthorized")
    stop_bytes = stop_path.read_bytes()
    stop_sha = hashlib.sha256(stop_bytes).hexdigest()
    if stop_sha != record["stop_sha256"]:
        raise GuardExceeded("record_mismatch")
    try:
        journal = lease.events(root)
    except (OSError, ValueError, TypeError, GuardExceeded) as exc:
        raise GuardExceeded("journal_unreadable") from exc
    prior = None
    for event in journal:
        if event.get("event") == AUDIT_EVENT and event.get("nonce") == nonce:
            prior = event
    if prior is not None and prior.get("stop_sha256") != stop_sha:
        raise GuardExceeded("record_ambiguous")
    return record, prior, stop_bytes, stop_sha


def consume(root, nonce, *, lock_path=None):
    """Consumer: retire the matching idle STOP under the existing worker lock."""
    record = read(root, nonce)
    if record["outcome"] is None:
        raise GuardExceeded("record_unavailable")
    owner = record["owner"]
    holder = current(root)
    if holder is None or holder.get("nonce") != nonce \
            or holder.get("owner") != owner:
        raise GuardExceeded("record_superseded")

    stop_path = Path(root) / STOP_NAME
    if stop_path.is_symlink() or not stop_path.is_file():
        return {"status": "absent", "owner": owner, "nonce": nonce,
                "outcome": record["outcome"]}
    if stop_path.read_text().strip() != owner:
        raise GuardExceeded("stop_owner_unauthorized")
    stop_bytes = stop_path.read_bytes()
    stop_sha = hashlib.sha256(stop_bytes).hexdigest()
    if stop_sha != record["stop_sha256"]:
        raise GuardExceeded("record_mismatch")

    try:
        journal = lease.events(root)
    except (OSError, ValueError, TypeError, GuardExceeded) as exc:
        raise GuardExceeded("journal_unreadable") from exc
    prior = None
    for event in journal:
        if event.get("event") == AUDIT_EVENT and event.get("nonce") == nonce:
            prior = event
    if prior is not None and prior.get("stop_sha256") != stop_sha:
        raise GuardExceeded("record_ambiguous")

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
            # The pointer, terminal record, prior audit and STOP bytes are ALL
            # re-read under this lock, so a fresh same-owner nonce that landed
            # while we waited can never be retired by this stale consumer.
            _record, prior, stop_bytes, stop_sha = _recheck_under_lock(
                root, nonce, owner, stop_path)
            if _active(root):
                raise GuardExceeded("lease_active_under_lock")
            if prior is not None:
                # Crash after audit, before unlink: finish it, no second audit.
                stop_path.unlink()
                return dict(prior, status="resumed")

            backup = _dir(root) / ("STOP." + nonce + ".bak")
            if backup.is_symlink():
                raise GuardExceeded("backup_exists")
            if backup.exists():
                # Crash after backup, before audit: reuse identical bytes.
                if backup.read_bytes() != stop_bytes:
                    raise GuardExceeded("backup_exists")
            else:
                fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(stop_bytes)
                    stream.flush()
                    os.fsync(stream.fileno())
            audit = {"schema": lease.SCHEMA, "event": AUDIT_EVENT,
                     "owner": owner, "nonce": nonce, "slot": record.get("slot"),
                     "outcome": record["outcome"], "reason": record.get("reason"),
                     "stop_sha256": stop_sha, "backup": str(backup),
                     "at_utc": time.time()}
            lease.append(root, audit)
            stop_path.unlink()
            _fsync_dir(stop_path.parent)
            return dict(audit, status="recovered")
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


# A blocked or already-closed reservation is normal; peers keep running.
DEFERRED = frozenset((
    "record_unavailable", "record_mismatch", "record_ambiguous",
    "record_superseded", "stop_owner_unauthorized", "stop_changed_under_lock",
    "lease_active", "lease_active_under_lock", "reservation_lock_busy",
))


def consume_all(root):
    """Consumer for BOTH the s6 STOP wait path and the PX supervisor loop."""
    results = []
    for record in records(root):
        if record["outcome"] is None:
            continue
        try:
            audit = consume(root, record["nonce"])
        except GuardExceeded as exc:
            if exc.reason not in DEFERRED:
                raise
            results.append({"slot": record.get("slot"), "status": "deferred",
                            "reason": exc.reason})
            continue
        results.append({"slot": record.get("slot"),
                        "status": "absent" if audit.get("status") == "absent"
                        else "recovered", "outcome": record["outcome"],
                        "reason": record.get("reason"),
                        "event": audit.get("event", audit.get("status"))})
    return results


def main(argv=None):
    """Outer-watcher producer + s6/supervisor consumer CLI."""
    parser = argparse.ArgumentParser(description="terminal STOP lifecycle")
    parser.add_argument("action", choices=("arm", "finish", "consume"))
    parser.add_argument("--root", required=True)
    parser.add_argument("--owner")
    parser.add_argument("--slot")
    parser.add_argument("--nonce")
    parser.add_argument("--outcome", choices=OUTCOMES)
    parser.add_argument("--reason")
    args = parser.parse_args(argv)
    if args.action == "arm":
        if not args.owner:
            parser.error("arm requires --owner")
        print(json.dumps(arm(args.root, args.owner, slot=args.slot),
                         sort_keys=True))
    elif args.action == "finish":
        if not args.nonce or not args.outcome:
            parser.error("finish requires --nonce and --outcome")
        print(json.dumps(terminal(args.root, args.nonce, args.outcome,
                                  reason=args.reason), sort_keys=True))
    else:
        print(json.dumps(consume_all(args.root), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
