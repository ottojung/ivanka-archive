"""Retire only rebuildable reads/mappings of superseded PX failures.

Dry run by default. Apply requires the existing exclusive worker lock or
explicit per-arm parallel archival, and a fresh exact-CID absence probe.
The default storage mode keeps each retired file as a proven, reversible zstd pair at its original
logical path; delete mode is an explicit operator choice. Never touch an
orphan, an ambiguous log, an unresolved infrastructure failure or a
scientific file.
"""
import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import stat
import tempfile
from pathlib import Path

from benchmarks import compressed_tables as codec
from fail_closed_guard import resource_pool
from benchmarks.retained_artifacts import (
    INTERMEDIATE_CSV, _load_sealed_evidence, logical_name, seal_terminal_evidence)

from . import px_cohort_scheduler as sched
from .px_retention import _observed_dead

ARCHIVE = re.compile(r"([a-z0-9-]+)-(PX-[RH][0-9]{3})\.attempt-001\Z")
SEAL = "superseded_disposable_evidence.json"
READ_SUFFIXES = {".fastq", ".fq", ".sam", ".bam", ".bai"}
INDEX_SUFFIXES = {".bt2", ".bt2i", ".bt2b", ".ebwt"}
ARCHIVE_MODE = "archive"
DELETE_MODE = "delete"
MODES = frozenset((ARCHIVE_MODE, DELETE_MODE))


def _fsync_dir(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _require_headroom(root, needed_bytes):
    """Founder Intent 018: no free-space gate; I/O errors fail honestly."""
    del root, needed_bytes
    return None


def _temp_bound(source_bytes):
    """Bound one temporary frame: source bytes, codec expansion and proof."""
    return source_bytes + (source_bytes >> 8) + codec.CHUNK + 4096


def _regular(path):
    if path.resolve() != path or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("nonregular or symlinked evidence")
    return path


def _read(path):
    value = json.loads(_regular(path).read_bytes())
    if not isinstance(value, dict):
        raise ValueError("evidence must be a JSON object")
    return value


def _sha(path):
    return sched.sha256_file(_regular(path))


def _absence(proof, cid):
    return (isinstance(proof, dict)
            and proof.get("pilot_container_id") == cid
            and proof.get("fresh_absence_check") is True)


def _reports(root):
    by_hash = {}
    for path in root.glob("run-*.json"):
        try:
            report = _read(path)
        except json.JSONDecodeError:
            # An ENOSPC-truncated report cannot attest its own arm. Bind the
            # refusal to its actual sibling log, not every unrelated receipt.
            # A malformed/symlinked log still refuses the scan rather than
            # letting a possibly ambiguous matching launcher disappear.
            digest = _sha(path.with_suffix(".log"))
            by_hash.setdefault(digest, []).append((path, None))
            continue
        digest = report.get("log_sha256")
        if isinstance(digest, str):
            by_hash.setdefault(digest, []).append((path, report))
    return by_hash


LEASE_SCHEMA = "ivanka.worker-lease.v1"
OWNERSHIP_STATES = frozenset(("active", "released", "reconciled"))
# State-less audit evidence is append-only history, never an ownership
# transition. Exact key sets are pinned: an unknown event, an extra field or
# a malformed audit record must still fail closed.
AUDIT_SHAPES = {
    "teardown_unverified": frozenset(
        ("at_utc", "cid", "event", "lease_id", "owner", "schema")),
    "bind_unavailable": frozenset(
        ("at_utc", "cidfile", "event", "lease_id", "owner", "schema")),
    "startup_abort": frozenset(
        ("at_utc", "cid", "cidfile", "detail", "event", "lease_id",
         "lease_state", "owner", "reason", "schema", "teardown",
         "teardown_result")),
    "stop_retired": frozenset(
        ("at_utc", "cid", "event", "lease", "owner", "proof", "schema")),
    "spawn_failed": frozenset(
        ("at_utc", "cidfile", "detail", "event", "lease_id", "owner", "schema")),
    "stop_terminal_retired": frozenset(
        ("at_utc", "backup", "event", "nonce", "outcome", "owner",
         "reason", "schema", "slot", "stop_sha256")),
}
# p1_harness._startup_abort emits these no-CID variants when the launcher
# never spawned or its exact handle already exited. They are audit-only.
_ABORT_ABSENT_CID = frozenset((
    "at_utc", "cidfile", "detail", "event", "late_cid",
    "late_cid_after_reap", "lease_id", "lease_state", "owner", "reason",
    "schema"))


def _known_audit_shape(event, record):
    shape = AUDIT_SHAPES.get(event) if isinstance(event, str) else None
    if shape is not None and frozenset(record) == shape:
        return True
    if event != "startup_abort":
        return False
    keys = frozenset(record)
    if keys == _ABORT_ABSENT_CID:
        return True
    return (keys == _ABORT_ABSENT_CID | {"launcher_alive"}
            and record["launcher_alive"] is False)


def _terminal_audit_identity(root, record):
    """Validate a state-less STOP retirement; it cannot close a worker lease."""
    nonce = record.get("nonce")
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("unknown worker lease schema")
    digest = record.get("stop_sha256")
    slot = record.get("slot")
    reason = record.get("reason")
    if (not isinstance(digest, str) or not sched.SHA256.fullmatch(digest)
            or record.get("outcome") not in ("success", "failure")
            or (slot is not None and not isinstance(slot, str))
            or (reason is not None and not isinstance(reason, str))
            or (record["outcome"] == "failure" and not reason)
            or record.get("backup") != str(root / "state" / "terminal"
                                            / ("STOP." + nonce + ".bak"))):
        raise ValueError("unknown worker lease schema")
    return nonce


def _owner_of(record):
    """Owner identity; legacy ownership events used the lease id as owner."""
    owner = record.get("owner")
    return owner if owner is not None else record.get("lease")


def _leases(root):
    records = {}
    for line in _regular(root / ".worker-lease.jsonl").read_text().splitlines():
        record = json.loads(line)
        if not isinstance(record, dict) or record.get("schema") != LEASE_SCHEMA:
            raise ValueError("unknown worker lease schema")
        state = record.get("state")
        if isinstance(state, str) and state in OWNERSHIP_STATES:
            lease = record.get("lease")
            if (not isinstance(lease, str) or not lease
                    or "event" in record):
                raise ValueError("unknown worker lease schema")
            records.setdefault(lease, []).append((line, record))
            continue
        # Only known state-less audit shapes may be skipped, and only
        # when their identity fields are well formed.
        event = record.get("event")
        if state is not None or not _known_audit_shape(event, record):
            raise ValueError("unknown worker lease schema")
        if event == "stop_terminal_retired":
            ident = _terminal_audit_identity(root, record)
        else:
            ident = (record.get("lease") if event == "stop_retired"
                     else record.get("lease_id"))
        stamp = record.get("at_utc")
        owner = record.get("owner")
        if (not isinstance(ident, str) or not ident
                or not isinstance(owner, str) or not owner
                or isinstance(stamp, bool) or not isinstance(stamp, (int, float))
                or not math.isfinite(stamp)
                or (event == "startup_abort"
                    and not isinstance(record.get("lease_state"), str))
                or (event == "teardown_unverified"
                    and (not isinstance(record.get("cid"), str)
                         or not sched.SHA256.fullmatch(record["cid"])))):
            raise ValueError("unknown worker lease schema")
    return records


def _latest_active(rows):
    """Replay lease.latest ownership semantics over pre-close rows only.

    A close is ignored unless it matches the owner and CID of the current
    active lease, so a later foreign/rebound active state remains authoritative
    and a historical close cannot release it.
    """
    active = None
    for _, row in rows:
        state = row.get("state")
        if state == "active":
            active = row
        elif state in ("released", "reconciled"):
            if active is None:
                continue
            close_cid = row.get("cid")
            active_cid = active.get("cid")
            if (_owner_of(row) == _owner_of(active)
                    and (close_cid is None or active_cid is None
                         or close_cid == active_cid)):
                active = None
    return active


def _rss_stop_report(prior, report, cid):
    """Recognize only an attested RSS stop with its own exact teardown."""
    from .px_ram_semantics import stop_observation
    from fail_closed_guard.teardown import valid_proof

    if (prior.get("failure_reason") != "observed_rss_limit"
            or report.get("status") != "failed"
            or report.get("resource_evidence_reason") != "observed_rss_limit"):
        return False
    try:
        observation = stop_observation(prior).get("resource_stop_observation")
    except ValueError:
        return False
    guard = report.get("guard_result")
    return (bool(observation)
            and report.get("resource_stop_observation") == observation
            and isinstance(guard, dict) and guard.get("cid") == cid
            and valid_proof(guard.get("teardown"), cid))


def _bound_report(root, prior, reports, leases, *, allow_rss_stop=False, allow_success=False):
    digest = prior.get("runner_receipt_sha256")
    if not isinstance(digest, str) or not sched.SHA256.fullmatch(digest):
        raise ValueError("missing launcher log digest")
    matches = reports.get(digest, [])
    if len(matches) != 1:
        raise ValueError("ambiguous or missing launcher report")
    path, report = matches[0]
    if report is None:
        raise ValueError("matching launcher report is malformed")
    log = path.with_suffix(".log")
    if _sha(log) != digest:
        raise ValueError("launcher log digest mismatch")
    cid = report.get("bound_cid")
    expected_reason = prior["failure_reason"]
    reason = report.get("reason")
    if reason == "disk_limit":
        reason = "disk_stop"
    from fail_closed_guard.teardown import valid_proof
    guard = report.get("guard_result")
    success = (allow_success and prior.get("outcome") == "success"
               and expected_reason is None and reason is None
               and report.get("status") == "finished"
               and type(report.get("exit_code")) is int and report["exit_code"] == 0
               and isinstance(guard, dict) and guard.get("cid") == cid
               and valid_proof(guard.get("teardown"), cid))
    if prior.get("outcome") == "success" and not success:
        raise ValueError("launcher lacks exact successful teardown proof")
    if (report.get("tool") != prior["tool_id"] or report.get("mode") != "pilot"
            or (report.get("status") != "killed"
                and not (allow_rss_stop and _rss_stop_report(prior, report, cid))
                and not success)
            or reason != expected_reason
            or not isinstance(cid, str) or not sched.SHA256.fullmatch(cid)
            or "pilot_cleanup_error" in report
            or not _absence(report.get("pilot_cleanup"), cid)):
        raise ValueError("launcher lacks matching terminal CID proof")
    rows = leases.get(path.stem.removeprefix("run-"), [])
    if not rows:
        raise ValueError("missing worker lease")
    line, last = rows[-1]
    if (last.get("state") != "released" or last.get("cid") != cid
            or not _absence(last.get("proof"), cid)):
        raise ValueError("worker lease not released for exact CID")
    # The authoritative immediately-prior ownership state must be the exact
    # active lease this close claims: a later foreign/rebound active row must
    # not be ignored in favour of an older matching one.
    active = _latest_active(rows[:-1])
    if (active is None or active.get("state") != "active"
            or active.get("cid") != cid
            or _owner_of(active) != _owner_of(last)):
        raise ValueError("foreign or rebound active lease state")
    return cid, {"launcher_report": _sha(path), "launcher_log": digest,
                 "released_lease": hashlib.sha256(line.encode()).hexdigest()}


def _bind(root, archive, reports, leases):
    match = ARCHIVE.fullmatch(archive.name)
    if not match or archive.resolve() != archive or not archive.is_dir():
        raise ValueError("not an exact superseded-attempt directory")
    tool, alias = match.groups()
    cohort = "physical" if alias.startswith("PX-R") else "synthetic"
    ident = f"{tool}-{cohort}-{alias}"
    canonical = root / "receipts" / (ident + ".json")
    original = root / "receipts" / "attempts" / (ident + ".attempt-001.json")
    _regular(canonical)
    _regular(sched.index_path(root))
    prior = _read(original)
    arm = {key: prior[key] for key in ("tool_id", "cohort", "alias",
           "input_sha256", "source_commit", "adapter_commit", "image_sha256")}
    if (sched.receipt_id(arm) != ident or prior.get("attempt") != 1
            or prior.get("outcome") != "failure"
            or prior.get("failure_reason") not in sched.INFRASTRUCTURE_FAILURE_REASONS):
        raise ValueError("not a pinned infrastructure failure")
    current = sched.verify_receipt(root, arm)
    if (not current or current.get("attempt") != 2
            or current.get("failure_reason") in sched.INFRASTRUCTURE_FAILURE_REASONS):
        raise ValueError("no resolved superseding terminal attempt")
    retry = sched.attempt_path(root, arm, 2)
    if _sha(retry) != _sha(canonical):
        raise ValueError("superseding receipt copy differs")
    if current["outcome"] == "success":
        output = root / "outputs" / f"{tool}-{alias}"
        finals = (output / sched.MAX_ARTIFACT,
                  output / "scratch" / sched.MAX_ARTIFACT)
        if not any(p.is_file() and _sha(p) == current["output_sha256"]
                   for p in finals):
            raise ValueError("superseding final MAX is not preserved")
    cid, source = _bound_report(root, prior, reports, leases)
    source.update(original_receipt=_sha(original),
                  superseding_receipt=_sha(canonical), launcher_container_id=cid)
    return prior, cid, source


def _disposable(path, scratch):
    # At top level MiCall's reads, alignments, indices and read-level tables
    # are reproducible. Nested native outputs are not: only the explicitly
    # known paired-read input is eligible there.
    if path.parent == scratch:
        name = logical_name(path.name)
        return (Path(name).suffix in READ_SUFFIXES | INDEX_SUFFIXES
                or name in INTERMEDIATE_CSV)
    return (path.name == "both_mates.fastq"
            and path.parent.parent == scratch
            and path.parent.name.startswith("assembly_"))


def _variant(path):
    """A stored compression frame or proof is not a new source candidate."""
    return path.name.endswith((codec.ZST_SUFFIX, codec.META_SUFFIX))


def _candidates(archive):
    scratch = archive / "scratch"
    if not scratch.exists():
        return []
    if scratch.resolve() != scratch or not scratch.is_dir():
        raise ValueError("unsafe scratch directory")
    paths = []
    for path in sorted(scratch.rglob("*")):
        if _disposable(path, scratch) and not _variant(path):
            info = _regular(path).stat()
            if info.st_nlink != 1:
                raise ValueError("multiply linked scratch file")
            paths.append((path, info.st_size, info.st_blocks * 512))
    return paths


def _expected(item):
    return item["sha256"], item["bytes"]


def _regular_variant(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("unsafe archived scratch variant")
    if path.resolve() != path or path.stat().st_nlink != 1:
        raise ValueError("unsafe archived scratch variant")
    return path


def _pair_state(path):
    frame = path.with_name(path.name + codec.ZST_SUFFIX)
    meta = path.with_name(path.name + codec.META_SUFFIX)
    has_frame = frame.exists() or frame.is_symlink()
    has_meta = meta.exists() or meta.is_symlink()
    return frame, meta, has_frame, has_meta


def _discard_partial_pair(path):
    """Repair an interrupted install while the verified plain source remains."""
    frame, meta, has_frame, has_meta = _pair_state(path)
    if has_frame and has_meta:
        raise ValueError("complete scratch proof cannot be repaired")
    for variant in (frame, meta):
        if variant.exists() or variant.is_symlink():
            _regular_variant(variant)
            variant.unlink()
    _fsync_dir(path.parent)


def _archived_state(path, item):
    """Verify an already-archived pair against the immutable sealed digest."""
    frame, meta, has_frame, has_meta = _pair_state(path)
    if not has_frame and not has_meta:
        return None
    if not has_frame or not has_meta:
        raise ValueError(
            "incomplete scratch proof without plain source; "
            "operator recovery required")
    _regular_variant(frame)
    _regular_variant(meta)
    if codec.logical_digest(path, format=codec.SCRATCH_FORMAT) != _expected(item):
        raise ValueError("archived scratch changed")
    return "archived"


def _entry_state(path, item, mode):
    expected = _expected(item)
    exists = path.exists() or path.is_symlink()
    if exists:
        info = _regular(path).stat()
        if info.st_nlink != 1:
            raise ValueError("multiply linked scratch file")
        if mode == ARCHIVE_MODE:
            _, _, has_frame, has_meta = _pair_state(path)
            # An interrupted install leaves one variant without its proof; the
            # plain source is authoritative and the pair is repaired on apply.
            if has_frame != has_meta:
                digest, size = _sha(path), info.st_size
            else:
                digest, size = codec.logical_digest(
                    path, format=codec.SCRATCH_FORMAT)
        else:
            digest, size = _sha(path), info.st_size
        if (digest, size) != expected:
            raise ValueError("sealed disposable file changed")
        return "plain"
    if mode == ARCHIVE_MODE:
        state = _archived_state(path, item)
        if state is not None:
            return state
    if mode == DELETE_MODE:
        _, _, has_frame, has_meta = _pair_state(path)
        if has_frame or has_meta:
            raise ValueError("archived scratch variant in delete mode")
        return "deleted"
    raise ValueError("sealed disposable file is missing")


def _seal(archive, prior, mode, source):
    if (archive / SEAL).exists() or (archive / SEAL).is_symlink():
        return
    files = [{"path": str(p.relative_to(archive)), "sha256": _sha(p),
              "bytes": size, "allocated": allocated}
             for p, size, allocated in _candidates(archive)]
    seal_terminal_evidence(archive, {"failure": prior, "files": files,
                                     "storage_mode": mode}, source, name=SEAL)


def _planned_entries(archive, prior, source, mode, *, seal_name=SEAL):
    evidence = _load_sealed_evidence(archive / seal_name, source)
    if evidence.get("failure") != prior:
        raise ValueError("sealed failure receipt differs")
    if evidence.get("storage_mode") != mode:
        raise ValueError("sealed storage mode differs")
    entries = evidence.get("files")
    if not isinstance(entries, list):
        raise ValueError("missing disposable manifest")
    planned = {}
    for item in entries:
        if (not isinstance(item, dict) or not isinstance(item.get("path"), str)
                or not isinstance(item.get("sha256"), str)
                or not isinstance(item.get("bytes"), int)):
            raise ValueError("invalid sealed disposable entry")
        path = archive / item["path"]
        if (path.resolve() != path or not path.is_relative_to(archive / "scratch")
                or _variant(path) or not _disposable(path, archive / "scratch")
                or path in planned):
            raise ValueError("unsafe sealed disposable path")
        planned[path] = item
    present = {p for p, _, _ in _candidates(archive)}
    if not present.issubset(planned):
        raise ValueError("scratch changed after seal")
    return planned


def _verify_all(archive, planned, mode):
    states = {}
    for path, item in sorted(planned.items()):
        states[path] = _entry_state(path, item, mode)
    return states


def _projected_allocated(path, frame, proof):
    """Allocated bytes of a prepared frame plus its proof before install."""
    payload = (json.dumps(proof, sort_keys=True, indent=2) + "\n").encode()
    handle, temp_name = tempfile.mkstemp(
        prefix=path.name + codec.META_SUFFIX + ".tmp.", dir=path.parent)
    os.close(handle)
    temp = Path(temp_name)
    try:
        temp.write_bytes(payload)
        return frame.stat().st_blocks * 512 + temp.stat().st_blocks * 512
    finally:
        temp.unlink(missing_ok=True)


def _archive_one(path, item, root):
    expected = _expected(item)
    frame, meta, has_frame, has_meta = _pair_state(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError("plain scratch missing before archival")
    if has_frame or has_meta:
        if has_frame and has_meta:
            _regular_variant(frame)
            _regular_variant(meta)
            if codec.logical_digest(
                    path, format=codec.SCRATCH_FORMAT) != expected:
                raise ValueError("archived scratch changed")
            # The pair was allocated by an earlier interrupted run; this run
            # frees exactly the plain file's allocated bytes by unlinking it.
            before = path.stat().st_blocks * 512
            path.unlink()
            _fsync_dir(path.parent)
            return before
        _discard_partial_pair(path)
    # Preflight the whole temporary frame before allocating any of it: zstd
    # expansion plus the proof must fit above the shared workspace reserve.
    _require_headroom(root, _temp_bound(item["bytes"]))
    frame, proof = codec.prepare_scratch(path)
    try:
        if (proof["original_sha256"], proof["original_size"]) != expected:
            raise ValueError("prepared scratch differs from seal")
        proof_bytes = (len(json.dumps(proof, sort_keys=True, indent=2)) + 1)
        needed = proof["compressed_size"] + proof_bytes
        _require_headroom(root, needed)
        if needed >= item["bytes"]:
            return 0  # no logical benefit: preserve the plain source
        before = path.stat().st_blocks * 512
        after = _projected_allocated(path, frame, proof)
        if after >= before:
            # Allocated savings, not logical size, decide. Leave the plain
            # file intact and let following entries still be processed.
            return 0
        codec.install_scratch(path, frame, proof)
        return before - after
    finally:
        codec.discard_scratch_frame(frame)


def _apply(archive, prior, cid, source, dead, root, *, mode, yield_requested=None):
    if mode not in MODES:
        raise ValueError("unknown storage mode")
    if not dead(root, cid):
        raise ValueError("exact CID absence not freshly observed")
    _seal(archive, prior, mode, source)
    planned = _planned_entries(archive, prior, source, mode)
    states = _verify_all(archive, planned, mode)
    reclaimed = 0
    for path, item in sorted(planned.items()):
        if yield_requested is not None and yield_requested():
            break
        state = states[path]
        if state in ("archived", "deleted"):
            continue
        if mode == ARCHIVE_MODE:
            gained = _archive_one(path, item, root)
            if gained:
                reclaimed += gained
            # A no-benefit entry keeps its original bytes and does not abort
            # the remaining profitable entries in this archive.
        else:
            before = path.stat().st_blocks * 512
            path.unlink()
            _fsync_dir(path.parent)
            reclaimed += before
    return reclaimed


def _scan(root, *, apply, only, dead, mode, yield_requested=None):
    output = {"mode": mode, "eligible": [], "skipped": [], "reclaimed_bytes": 0}
    archives = root / "outputs" / "attempts"
    if not archives.exists():
        return output
    if archives.resolve() != archives or not archives.is_dir():
        raise ValueError("unsafe attempt archive root")
    reports, leases = _reports(root), _leases(root)
    for archive in sorted(archives.iterdir()):
        if only is not None and archive.name != only:
            continue
        try:
            prior, cid, source = _bind(root, archive, reports, leases)
            candidates = _candidates(archive)
            size = sum(allocated for _, _, allocated in candidates)
            if not size:
                seal = archive / SEAL
                if not (apply and seal.exists() and not seal.is_symlink()):
                    continue
                evidence = _load_sealed_evidence(seal, source)
                if evidence.get("storage_mode") != mode:
                    continue
                planned = _planned_entries(archive, prior, source, mode)
                states = _verify_all(archive, planned, mode)
                if all(s in ("archived", "deleted") for s in states.values()):
                    continue
                size = sum(planned[p]["bytes"] for p, s in states.items()
                           if s == "plain")
            if apply:
                if yield_requested is not None and yield_requested():
                    output["deferred"] = True
                    break
                output["reclaimed_bytes"] += _apply(
                    archive, prior, cid, source, dead, root, mode=mode,
                    yield_requested=yield_requested)
                if yield_requested is not None and yield_requested():
                    output["deferred"] = True
            output["eligible"].append({"archive": archive.name, "bytes": size})
        except (ValueError, OSError, KeyError, TypeError, RuntimeError,
                codec.TableError) as exc:
            output["skipped"].append({"archive": archive.name, "reason": str(exc)})
    return output


def _lock(root):
    """Hold the actual shared worker lock, rejecting a replaced inode."""
    lock_path = _regular(root / ".global-worker.lock")
    lock = lock_path.open("r+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not os.path.samestat(os.fstat(lock.fileno()),
                                _regular(lock_path).stat()):
            raise ValueError("worker lock inode changed")
    except Exception:
        lock.close()
        raise
    return lock


def retire(root, *, apply=False, only=None, dead=_observed_dead,
           mode=ARCHIVE_MODE):
    root = Path(root).resolve(strict=True)
    if not apply:
        return _scan(root, apply=False, only=only, dead=dead, mode=mode)
    if mode not in MODES:
        raise ValueError("unknown storage mode")
    with _lock(root):
        return _scan(root, apply=True, only=only, dead=dead, mode=mode)


def retire_parallel(root, *, only, dead=_observed_dead):
    """Archive one exact superseded attempt without stopping unrelated arms.

    This mode is reversible only. The dispatcher uses the same exact arm
    lock before the shared worker barrier; legacy writers and registry
    mutations still require the exclusive barrier. Yield to a pending
    foreground maintenance request between logical files.
    """
    root = Path(root).resolve(strict=True)
    match = ARCHIVE.fullmatch(only or "")
    if not match:
        raise ValueError("parallel archival requires one exact attempt name")
    tool, alias = match.groups()
    cohort = "physical" if alias.startswith("PX-R") else "synthetic"
    key = f"px:{tool}-{cohort}-{alias}"
    locks = root / "state" / "parallel-arm-locks"
    claims = root / "state" / "parallel-claims"
    if any(p.resolve() != p or not p.is_dir() for p in (locks, claims)):
        raise ValueError("missing or unsafe parallel lock or claim directory")
    barrier = _regular(root / ".global-worker.lock")
    identity = barrier.stat()
    lock = locks / (hashlib.sha256(key.encode()).hexdigest() + ".lock")

    yielded = False

    def maintenance_requested():
        nonlocal yielded
        yielded |= any(p.exists() or p.is_symlink() for p in
                       (root / "STOP", root / "P1_BOUNDARY_CLAIM"))
        return yielded

    if maintenance_requested():
        raise ValueError("foreground maintenance requested")
    with resource_pool.locked(lock, blocking=False):
        with resource_pool.locked(barrier, shared=True, blocking=False):
            if not os.path.samestat(identity, _regular(barrier).stat()):
                raise ValueError("worker lock inode changed")
            if maintenance_requested():
                raise ValueError("foreground maintenance requested")
            claim = resource_pool._path(root, key)
            if claim.exists() or claim.is_symlink():
                raise ValueError("target has an outstanding resource claim")
            return _scan(root, apply=True, only=only, dead=dead,
                         mode=ARCHIVE_MODE, yield_requested=maintenance_requested)


def _restore_entries(archive, evidence, root):
    """Rebuild each proven frame at its original path and retire the frame."""
    restored = []
    for item in evidence["files"]:
        path = archive / item["path"]
        if (path.resolve() != path or not path.is_relative_to(archive / "scratch")
                or _variant(path) or not _disposable(path, archive / "scratch")):
            raise ValueError("unsafe sealed disposable path")
        expected = _expected(item)
        if path.exists() or path.is_symlink():
            if not path.is_file() or path.is_symlink():
                raise ValueError("unsafe restored scratch target")
            _, _, has_frame, has_meta = _pair_state(path)
            if has_frame != has_meta:
                _discard_partial_pair(path)
                digest, size = _sha(path), path.stat().st_size
            else:
                digest, size = codec.logical_digest(
                    path, format=codec.SCRATCH_FORMAT)
            if (digest, size) != expected:
                raise ValueError("archived scratch changed")
            continue
        meta_path = path.with_name(path.name + codec.META_SUFFIX)
        frame_path = path.with_name(path.name + codec.ZST_SUFFIX)
        if not (frame_path.exists() or frame_path.is_symlink()
                or meta_path.exists() or meta_path.is_symlink()):
            raise ValueError("archived scratch is missing")
        if not (meta_path.is_file() and frame_path.is_file()):
            raise ValueError("incomplete scratch proof")
        _regular_variant(frame_path)
        _regular_variant(meta_path)
        proof = codec.load_meta(meta_path, format=codec.SCRATCH_FORMAT)
        if (proof["original_sha256"], proof["original_size"]) != expected:
            raise ValueError("archived proof differs from seal")
        _require_headroom(root, item["bytes"])
        handle, temp_name = tempfile.mkstemp(
            prefix="." + path.name + ".restore.", dir=path.parent)
        os.close(handle)
        temp = Path(temp_name)
        try:
            digest, size = hashlib.sha256(), 0
            with temp.open("wb") as target:
                for block in codec.logical_bytes(
                        path, format=codec.SCRATCH_FORMAT):
                    target.write(block)
                    digest.update(block)
                    size += len(block)
                target.flush()
                os.fsync(target.fileno())
            if (digest.hexdigest(), size) != expected:
                raise ValueError("restored scratch differs from seal")
            os.replace(temp, path)
            _fsync_dir(path.parent)
            frame_path.unlink()
            meta_path.unlink()
            _fsync_dir(path.parent)
            restored.append(str(path))
        finally:
            temp.unlink(missing_ok=True)
    return restored


def restore(root, *, only=None, dead=_observed_dead):
    """Restore proven archived scratch at its original logical paths."""
    root = Path(root).resolve(strict=True)
    archives = root / "outputs" / "attempts"
    if not archives.exists():
        return {"restored": [], "skipped": []}
    if archives.resolve() != archives or not archives.is_dir():
        raise ValueError("unsafe attempt archive root")
    reports, leases = _reports(root), _leases(root)
    restored, skipped = [], []
    with _lock(root):
        for archive in sorted(archives.iterdir()):
            if only is not None and archive.name != only:
                continue
            try:
                prior, cid, source = _bind(root, archive, reports, leases)
                if not dead(root, cid):
                    raise ValueError("exact CID absence not freshly observed")
                seal = archive / SEAL
                if not seal.exists() or seal.is_symlink():
                    continue
                evidence = _load_sealed_evidence(seal, source)
                if (evidence.get("failure") != prior
                        or evidence.get("storage_mode") != ARCHIVE_MODE):
                    raise ValueError("seal does not describe archived scratch")
                _require_headroom(root, sum(e["bytes"] for e in evidence["files"]))
                restored.extend(_restore_entries(archive, evidence, root))
            except (ValueError, OSError, KeyError, TypeError, RuntimeError,
                    codec.TableError) as exc:
                skipped.append({"archive": archive.name, "reason": str(exc)})
    return {"restored": restored, "skipped": skipped}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--only", help="one exact attempt archive name")
    parser.add_argument("--mode", choices=sorted(MODES), default=ARCHIVE_MODE)
    parser.add_argument("--parallel", action="store_true",
                        help="archive one exact superseded attempt under its shared-worker barrier")
    parser.add_argument("--restore", action="store_true",
                        help="rebuild archived scratch at its original path")
    args = parser.parse_args()
    if args.parallel:
        if not args.apply or args.restore or args.mode != ARCHIVE_MODE or not args.only:
            parser.error("--parallel requires --apply --only and archive mode")
        print(json.dumps(retire_parallel(args.root, only=args.only), indent=2))
    elif args.restore:
        print(json.dumps(restore(args.root, only=args.only), indent=2))
    else:
        print(json.dumps(retire(args.root, apply=args.apply, only=args.only,
                                mode=args.mode), indent=2))


if __name__ == "__main__":
    main()
