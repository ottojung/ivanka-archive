"""Independent watchdog over every durable lease in the project root.

The controller owns each arm; this module owns only observation and the
fail-closed consequence. It discovers active leases from the append-only
journal, verifies the exact CID in the pinned store, reads the controller
heartbeat and a bounded process tree, and records immutable evidence of any
action it takes. It never signals a PID, never chooses a container by name or
listing order, and never writes a benchmark receipt.
"""
import json
import math
import os
import re
import time
from pathlib import Path

from . import (binding, build, heartbeat, identity, lease, orphans, proc,
               startup, store, teardown, tree)
from .errors import GuardExceeded

SCHEMA = "ivanka.watchdog-evidence.v1"
HEARTBEAT_SCHEMA = heartbeat.SCHEMA
EVIDENCE_NAME = ".watchdog-evidence.jsonl"

# The policy ceiling is 4 GiB. The enforced arm budget stays the stricter
# decimal 4e9 bytes; the upper bound is never raised to the ceiling.
RSS_UPPER_BOUND = 4 * 1024 ** 3
RSS_LIMIT = 4_000_000_000
DEFAULT_WALL_SECONDS = 2400
DEFAULT_INTERVAL = 0.5
DEFAULT_HEARTBEAT_MAX_AGE = heartbeat.ALIVE_MAX_AGE
# A cidfile can appear before the controller publishes the bound fingerprint
# or even updates its heartbeat CID. This grace is bounded by durable
# acquisition, a fresh live controller heartbeat, and exact-CID inspection in
# the pinned store; it never extends the arm wall deadline.
DEFAULT_STARTUP_BIND_GRACE = 120.0
# A natural group finalization may excuse only a *measurement* gap. Kernel
# identity drift (identity_lost) is never an absence and must always fail
# closed, including when the launcher reports a terminal exit status. The one
# narrow exception below is a build-mode leader reaped before the observer's
# read, proven absent by a fresh re-snapshot with a live exact controller
# (BUILD_GROUP_FINALIZATION_REASONS); no pilot or reused PID is ever excused.
GROUP_FINALIZATION_REASONS = frozenset({"measurement_unavailable"})
# A fast process-group build helper (COPY-only or generic) can finish, be
# reaped and have its PID reused before the independent observer re-locates the
# bound leader. startup.locate then reports identity_lost because the bound PID
# is gone, even though the controller is still live and proving its own natural
# exit. That is a natural-finalization CANDIDATE only for build-mode process
# groups and only after a fresh re-snapshot proves the exact group absent (or
# quiescent) with a live, identity-matching controller. Genuine PID reuse,
# ambiguous/partial snapshots and every pilot arm still fail closed, and the
# observer never signals any PID.
BUILD_GROUP_FINALIZATION_REASONS = GROUP_FINALIZATION_REASONS | {"identity_lost"}
# Build-only observer RSS resampling budget. Mirrors the controller-side
# watch_bound retry but is applied to the INDEPENDENT observer: a transient
# live-VmRSS gap is re-sampled a bounded number of times inside the SAME
# durable wall budget. It never retries identity_lost, never extends the
# deadline, never skips an unreadable member and issues no capacity probe.
BUILD_OBSERVER_RSS_RESNAPSHOT = 3
# A build-mode group leader can be reaped while its controller is still
# finishing teardown. A single finalization snapshot may then see
# identity_lost before the exact group is absent/quiescent. Re-read a bounded
# number of fresh process tables inside the SAME durable wall budget. Every
# re-read re-verifies the same live controller; no PID is signalled, no
# absence is fabricated, and persistent ambiguity still fails closed.
NATURAL_EXIT_OBSERVER_RESNAPSHOT_LIMIT = 16
# A clean refusal of an unsupported lease is not a failure of the observer.
# Keeping readiness intact lets admission name the unsupported mode itself.
READINESS_PRESERVING_REASONS = frozenset({"unsupported_lease"})

# Distinguishes "the caller did not pre-inspect" from "the exact CID was
# inspected and proved absent". The latter is a verified observation, not an
# omitted step, so it must still take the second-inspect absence path.
_UNSET = object()


def evidence_path(root):
    """Project-owned evidence journal; never supplied by the container."""
    return Path(root) / EVIDENCE_NAME


def append_evidence(root, event):
    """Append one fsynced observation; earlier evidence is never rewritten."""
    fd = os.open(str(evidence_path(root)), os.O_WRONLY | os.O_APPEND | os.O_CREAT,
                 0o600)
    try:
        os.write(fd, (json.dumps(event, sort_keys=True, default=str) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)


def read_evidence(root):
    """Return validated evidence, failing closed on tamper or corruption."""
    path = evidence_path(root)
    if not path.exists() and not path.is_symlink():
        return []
    if path.is_symlink() or not path.is_file():
        raise GuardExceeded("journal_unavailable")
    table = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise GuardExceeded("journal_unreadable") from exc
        if not isinstance(event, dict) or event.get("schema") != SCHEMA:
            raise GuardExceeded("journal_unreadable")
        table.append(event)
    return table


pin_env = store.pin_env
verify_namespace = store.verify_namespace


def read_heartbeat(path, *, monotonic=None,
                   max_age=DEFAULT_HEARTBEAT_MAX_AGE, worker=None):
    """Read a heartbeat; malformed, future, non-finite or stale ages fail."""
    clock = monotonic if monotonic is not None else time.monotonic
    target = Path(path)
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise GuardExceeded("heartbeat_unreadable")
    if not target.exists():
        raise GuardExceeded("heartbeat_missing")
    try:
        lines = target.read_text().splitlines()
        event = json.loads(lines[-1])
    except (OSError, ValueError, IndexError) as exc:
        raise GuardExceeded("heartbeat_unreadable") from exc
    finger = event.get("fingerprint") if isinstance(event, dict) else None
    pid = event.get("pid") if isinstance(event, dict) else None
    if (not isinstance(event, dict) or event.get("schema") != HEARTBEAT_SCHEMA
            or (worker is not None and event.get("lease") != str(worker))
            or not isinstance(pid, int) or pid <= 0
            or not isinstance(finger, list) or len(finger) < 2):
        raise GuardExceeded("heartbeat_unreadable")
    try:
        at = float(event["at_monotonic"])
    except (KeyError, TypeError, ValueError) as exc:
        raise GuardExceeded("heartbeat_unreadable") from exc
    age = clock() - at
    if not math.isfinite(at) or not math.isfinite(age) or age < 0:
        raise GuardExceeded("heartbeat_unreadable")
    if age > max_age:
        raise GuardExceeded("heartbeat_stale")
    return {"lease": event.get("lease"), "pid": pid,
            "fingerprint": tuple(finger),
            "cmdline_sha": event.get("cmdline_sha"), "cid": event.get("cid"),
            "age_seconds": age}


def observe_controller(heartbeat_record, table):
    """Confirm the heartbeat still belongs to a live process with that identity."""
    finger = heartbeat_record["fingerprint"]
    bound = {"pid": heartbeat_record["pid"], "fingerprint": list(finger),
             "starttime": finger[0], "pid_ns": finger[1],
             "cmdline_sha": heartbeat_record.get("cmdline_sha"),
             "stable": len(finger) == 2}
    if bound["stable"]:
        pid = startup.locate(bound, table, bound_pid=heartbeat_record["pid"])
    else:
        pid = identity.locate(tuple(finger), table,
                              bound_pid=heartbeat_record["pid"])
    # Legacy fingerprints locate by identity tick alone. An unrelated process
    # on the same starttime/namespace tick must never stand in for the bound
    # controller: that would make a foreign record satisfy live-controller
    # proof. The heartbeat PID selects the controller; no other PID qualifies.
    if pid != heartbeat_record["pid"]:
        raise GuardExceeded("identity_lost")
    return {"pid": pid, "identity": startup.observation(bound, table)}


def controller_present(heartbeat_record, table):
    """Re-verify the exact live controller against a fresh snapshot.

    ``check_once`` proves controller liveness on its first snapshot. A
    re-snapshot used to finalize a group must be held to the same standard: a
    vanished or drifted controller must not silently authorize a natural exit.
    A Z/X/x controller is not live proof. Any identity change raises (never
    retried); an absent, unreadable or exited record returns False so the
    caller fails closed.
    """
    if heartbeat_record is None:
        return False
    try:
        observed = observe_controller(heartbeat_record, table)
        pid = observed.get("pid")
        if pid is None:
            return False
        record = table.get(pid)
        if record is None or record.get("structural_unavailable"):
            return False
        if record.get("state") in proc.EXIT_STATES:
            return False
        return True
    except GuardExceeded:
        return False


def discover_workers(root):
    """Every active lease is supervised; ids are never pinned by an operator."""
    current = lease.latest(lease.events(root))
    return sorted(worker for worker, event in current.items()
                  if event.get("state") == "active")


def bound_from_lease(root, worker, env):
    """Resolve the exact CID from a durable lease or its trusted cidfile.

    A cidfile recorded in an active lease may appear after its owner dies. It
    is read only from the project-owned lease path, never discovered by
    listing containers. The resulting CID is still verified in the pinned
    store before any action is taken.
    """
    current = lease.latest(lease.events(root)).get(str(worker))
    if current is None:
        return {"state": "absent"}
    state = current.get("state")
    if state in lease.CLOSED:
        return {"state": "released", "cid": current.get("cid")}
    mode = current.get("mode")
    if state == "active" and mode == "build":
        start = current.get("at_utc")
        if not isinstance(start, (int, float)) or not math.isfinite(start):
            raise GuardExceeded("invalid_lease")
        pid, pgid = current.get("pid"), current.get("pgid")
        finger = current.get("fingerprint")
        graphroot = current.get("graphroot")
        digest = current.get("storage_conf_sha256")
        has_binding = any(value is not None
                          for value in (pgid, finger, graphroot, digest))
        if not has_binding:
            if current.get("group_bound") is True:
                return {"state": "pending_group", "mode": mode,
                        "durable_start": start}
            # Legacy unbound builds were never supervised by this watchdog.
            return {"state": "unsupported"}
        if (not current.get("group_bound")
                and pgid is None and graphroot is None and digest is None):
            # A legacy PID/fingerprint-only build binding stays unsupported.
            return {"state": "unsupported"}
        if (isinstance(pid, int) and not isinstance(pid, bool) and pid > 0
                and pgid == pid
                and isinstance(finger, (list, tuple)) and len(finger) == 3
                and isinstance(finger[0], int) and not isinstance(finger[0], bool)
                and finger[0] > 0
                and isinstance(finger[1], int) and not isinstance(finger[1], bool)
                and finger[1] > 0
                and isinstance(finger[2], str) and finger[2]
                and isinstance(graphroot, str) and graphroot
                and isinstance(digest, str)
                and re.fullmatch(r"[0-9a-f]{64}", digest)):
            return {"state": "bound_group", "mode": mode,
                    "pid": pid, "pgid": pgid, "fingerprint": finger,
                    "stable": False, "graphroot": graphroot,
                    "durable_start": start}
        # A committed but malformed binding is never downgraded to pending.
        raise GuardExceeded("invalid_lease")
    if state == "active" and mode == "copy_overlay":
        start = current.get("at_utc")
        if not isinstance(start, (int, float)) or not math.isfinite(start):
            raise GuardExceeded("invalid_lease")
        pid, pgid = current.get("pid"), current.get("pgid")
        finger = current.get("fingerprint")
        if (isinstance(pid, int) and pid > 0 and pgid == pid
                and isinstance(finger, (list, tuple)) and len(finger) >= 2):
            bound = {"state": "bound_group", "mode": mode,
                     "pid": pid, "pgid": pgid, "fingerprint": finger,
                     "stable": len(finger) == 2,
                     "graphroot": current.get("graphroot"),
                     "durable_start": start}
            bound.update({"plan_sha256": current.get("plan_sha256"),
                          "baseline_ids": current.get("baseline_ids") or [],
                          "base_image": current.get("base_image"),
                          "base_layers": current.get("base_layers") or []})
            return bound
        return {"state": "pending_group", "mode": mode,
                "durable_start": start}
    if state != "active" or current.get("mode") != "pilot":
        return {"state": "unsupported"}
    start = current.get("at_utc")
    if not isinstance(start, (int, float)) or not math.isfinite(start):
        raise GuardExceeded("invalid_lease")
    cid = current.get("cid")
    source = "journal"
    if cid is None and current.get("cidfile"):
        try:
            cid = binding.read_cid(current["cidfile"])
        except GuardExceeded:
            cid = None
        source = "cidfile" if cid is not None else None
    if cid is None:
        return {"state": "pending", "cidfile": current.get("cidfile"),
                "durable_start": start, "cid_source": None}
    if not isinstance(cid, str) or not binding.CID.fullmatch(cid):
        raise GuardExceeded("invalid_lease")
    finger = current.get("fingerprint")
    bound = {"state": "bound", "cid": cid, "pid": current.get("pid"),
             "fingerprint": finger, "cidfile": current.get("cidfile"),
             "cid_source": source, "durable_start": start}
    if isinstance(finger, (list, tuple)) and len(finger) >= 2:
        bound["stable"] = len(finger) == 2
    return bound


def _group_anchor(bound, pid):
    finger = bound["fingerprint"]
    return {"pid": pid, "fingerprint": list(finger),
            "starttime": finger[0], "pid_ns": finger[1],
            "cmdline_sha": finger[2] if len(finger) > 2 else None,
            "stable": bound.get("stable", len(finger) == 2)}


def group_still_owned(bound, table):
    """True only when the exact bound leader and group are still live."""
    try:
        verify_group_bound(bound, table)
        return True
    except GuardExceeded:
        return False


def group_absent(bound, table):
    """True when neither the bound kernel identity nor its PGID remain.

    Absence is keyed on immutable kernel facts and the bound PGID, never on
    PID occupancy. A PID previously used by the bound leader may legitimately
    be reused by an UNRELATED process with a different starttime/namespace and
    a different PGID: the exact bound group is still gone, that new process is
    never signalled, and accepting natural finalization is safe exact absence.
    A reuse that keeps the bound identity OR the bound PGID is NOT absence:
    group_quiesced and verify_group_bound both reject it. Every unreadable
    record still fails closed via group_absence_proven before this is consumed.
    """
    identity_keys = tuple(bound["fingerprint"][:2])
    for record in table.values():
        if ((record.get("starttime"), record.get("pid_ns")) == identity_keys
                or record.get("pgid") == bound.get("pgid")):
            return False
    return True


def _quiesced_member(record):
    """True only for a kernel-proven exited member with valid structural facts.

    A fast COPY helper can be sampled in the transient ``X``/``x`` dead state
    rather than as a ``Z`` zombie. Both are no longer runnable and carry a
    null VmRSS, but a dead state is accepted only with ``exit_proven``: proc
    sets that flag after two ``stat`` reads confirm the identical kernel
    starttime, so a reused PID can never be mistaken for this task. Positive
    RSS, an unreadable or unknown state, or missing structural identity stay
    ambiguous and fail closed.
    """
    if record.get("structural_unavailable"):
        return False
    state = record.get("state")
    if state not in proc.EXIT_STATES:
        return False
    if state != "Z" and record.get("exit_proven") is not True:
        return False
    if any(record.get(key) is None for key in ("starttime", "pid_ns", "pgid")):
        return False
    rss = record.get("rss")
    return rss is None or (isinstance(rss, int) and rss == 0)


def group_quiesced(bound, table):
    """True when the bound group has no live/runnable members.

    After natural completion a descendant may remain as a kernel-verified zombie
    (state Z) with the original PGID. That member is quiescent, not reaped; the
    proof accepts it only when every member of the exact bound PGID is a proven
    zombie with valid structural facts and no positive RSS. Membership is by the
    bound PGID alone: a process that merely shares the leader's starttime and
    PID-namespace tick but sits in a different PGID is unrelated and must never
    be treated as bound. Any live, unreadable, unknown, reused-leader, ambiguous,
    positive-RSS zombie or escaped live descendant fails closed.
    """
    # A partial snapshot cannot prove quiescence: an unreadable /proc record
    # with an unknown PGID may hide a still-live member of the exact group.
    if any(item.get("structural_unavailable") for item in table.values()):
        return False
    identity_keys = tuple(bound["fingerprint"][:2])
    pgid = bound.get("pgid")
    bound_pid = bound.get("pid")
    # Bind members by the exact PGID, never by the leader's starttime tick. A
    # same-tick process in another PGID is neither a bound member nor exempt
    # from any check merely because it shares the leader's immutable identity.
    members = [(pid, record) for pid, record in table.items()
               if record.get("pgid") == pgid]
    if any(record.get("structural_unavailable") for _, record in members):
        return False
    if not members:
        return False
    # The leader is located by its exact bound PID plus immutable kernel facts,
    # never by starttime alone: unrelated processes can share a starttime tick.
    # It may be absent (reaped) or present as a quiescent zombie.
    leader = table.get(bound_pid)
    if leader is not None:
        if ((leader.get("starttime"), leader.get("pid_ns")) != identity_keys
                or leader.get("pgid") != pgid
                or not _quiesced_member(leader)):
            return False
    for pid, record in members:
        # Only the exact bound PID was validated above. Every other member of
        # the bound PGID must independently prove it is a quiescent zombie,
        # including any same-tick sibling that the old tick-based skip ignored.
        if pid == bound_pid:
            continue
        if record.get("pgid") != pgid:
            return False
        if not _quiesced_member(record):
            return False
    # Descendants of a quiescent group cannot be live; a live or ambiguous
    # process reparented outside the PGID is an escaped descendant.
    member_pids = {pid for pid, _ in members}
    descendants = set(tree.descendants(table, bound_pid))
    for pid, record in table.items():
        if pid in member_pids:
            continue
        if pid in descendants or record.get("ppid") == bound_pid:
            if record.get("structural_unavailable"):
                return False
            if not _quiesced_member(record):
                return False
    # Explicitly a quiescence proof: no reaping is claimed and no absence is
    # asserted for the still-visible zombie PIDs/PGID.
    return {"quiescent": True, "quiescent_zombies": len(members)}


def group_absence_proven(bound, table):
    """True only when a trustworthy snapshot proves the exact group is gone.

    An unreadable /proc record leaves the bound group's fate unknown, so a
    partial snapshot cannot prove absence. This is the proof consumed by group
    teardown, including the case where a fast COPY-only helper exited on its
    own before its stop callback ran.
    """
    if any(item.get("structural_unavailable") for item in table.values()):
        return False
    return group_absent(bound, table)


def verify_group_bound(bound, table):
    """Verify the exact session leader and its process group, never a reused PID."""
    finger = bound["fingerprint"]
    anchor = _group_anchor(bound, bound["pid"])
    if anchor["stable"]:
        pid = startup.locate(anchor, table, bound_pid=bound["pid"])
    else:
        pid = identity.locate(tuple(finger), table, bound_pid=bound["pid"])
    record = table[pid]
    pgid = record.get("pgid")
    if pgid is None:
        raise GuardExceeded("measurement_unavailable")
    if pgid != bound["pgid"] or bound["pgid"] != bound["pid"]:
        raise GuardExceeded("identity_lost")
    # The bound leader must remain a genuinely observed live process. A
    # A proven-exited exception is only for short-lived members of a
    # process-group build (COPY-only or generic); it may never excuse an
    # unreadable or dead group leader.
    if (record.get("pid") != pid or record.get("rss") is None
            or record.get("state") in proc.EXIT_STATES):
        raise GuardExceeded("measurement_unavailable")
    members = {member for member, item in table.items()
               if item.get("pgid") == pgid}
    members.update(tree.descendants(table, pid))
    # Process-group build trees (COPY-only or generic) may contain a child
    # that exited between stat and status reads. tree.rss_bytes skips only
    # records with two stat reads proving the same PID starttime and a Z/X/x
    # exit; every live unreadable observation still fails closed. Pilots keep
    # the strict path because they are not build-mode process groups.
    build_only = (bound.get("state") == "bound_group"
                  and bound.get("mode") in ("copy_overlay", "build"))
    return {"pid": pid, "pgid": pgid,
            "rss": tree.rss_bytes(table, members, allow_exited=build_only),
            "members": len(members),
            "identity": startup.observation(anchor, table)}


def verify_bound(bound, env, table, *, heartbeat_record=None, wall=None,
                 startup_bind_grace=DEFAULT_STARTUP_BIND_GRACE,
                 controller_live=False, first_pid=_UNSET, resnapshot=None,
                 rss_resnapshot=0, controller_check=None, deadline_expired=None):
    """Re-inspect the exact CID in the pinned store and measure its tree.

    ``check_once`` inspects the exact CID *before* it samples ``table`` and
    passes that result as ``first_pid``. This function then re-inspects the
    same CID before measuring or permitting a pending bind: a different PID is
    terminal identity drift. Neither form of pending bind (published or
    unpublished heartbeat CID) outlives the bounded durable-start grace.
    Direct callers that do not supply ``first_pid`` keep the legacy
    single-inspect behaviour.

    A cidfile can appear before the controller publishes the bound fingerprint
    or updates its heartbeat CID from None. While the controller heartbeat is
    fresh/live, the exact CID still resolves to the same PID, and the arm is
    within a bounded startup grace from durable acquisition, that is a healthy
    bind in progress, not an orphan: observe it without teardown. A dead/expired
    heartbeat never reaches this branch (check_once fails closed first) and a
    heartbeat naming a different CID is identity_lost, so pending_bind cannot
    mask an orphan.

    A naturally exited or already removed CID is not a breach: a live controller
    is allowed to finalize its own natural completion. Absence is accepted only
    on two consecutive exact-CID inspections while a freshly verified, matching
    live controller is present; a PID that was live at the first inspection
    needs a third inspection proving it did not reappear or drift. No receipt
    or lease is released by this observation. Malformed or mismatched inspect
    output is a verification failure, never an absence, and a dead, foreign or
    uncertain controller with an absent CID still fails closed.
    """
    if bound.get("state") == "bound_group":
        build_mode = bound.get("mode") in ("copy_overlay", "build")
        try:
            return verify_group_bound(bound, table)
        except GuardExceeded as exc:
            retry_identity_lost = False
            # A build-mode observer may resample a transient live-VmRSS gap a
            # bounded number of times. This mirrors the controller's own
            # watch_bound retry but stays inside the ORIGINAL durable wall
            # budget, requires the same exact live controller on every fresh
            # snapshot, never retries identity_lost and never accepts a partial
            # sample. A persistent gap falls through to the fail-closed path.
            if (exc.reason == "measurement_unavailable" and build_mode
                    and rss_resnapshot > 0 and resnapshot is not None
                    and controller_live and heartbeat_record is not None
                    and (deadline_expired is None or not deadline_expired())):
                retry_identity_lost = False
                for _ in range(rss_resnapshot):
                    if deadline_expired is not None and deadline_expired():
                        break
                    fresh = resnapshot()
                    if deadline_expired is not None and deadline_expired():
                        break
                    if (controller_check is not None
                            and not controller_check(fresh)):
                        break  # vanished/drifted controller: never retried
                    try:
                        sampled = verify_group_bound(bound, fresh)
                    except GuardExceeded as retry_exc:
                        # identity_lost may be a reaped leader (natural-exit
                        # candidate) or a genuine reuse. Do not erase it: record
                        # it and let the finalization proof decide; the proof
                        # accepts only exact absence/quiescence and rejects same
                        # identity or same PGID reuse.
                        if retry_exc.reason == "identity_lost":
                            retry_identity_lost = True
                            break
                        # Only a repeated measurement gap may consume another
                        # bounded sample. Other hard failures remain fail-closed.
                        if retry_exc.reason != "measurement_unavailable":
                            raise
                        continue
                    if deadline_expired is not None and deadline_expired():
                        break
                    return dict(sampled, observer_rss_resnapshot=True)
            # measurement_unavailable may be excused for any bound group. An
            # identity_lost is a genuine breach everywhere EXCEPT a build-mode
            # group whose leader was reaped before this sample and whose exact
            # group a fresh re-snapshot proves absent/quiescent. A fast COPY
            # helper can exit between the controller's receipt and this read,
            # so the stale snapshot alone must never authorize finalization:
            # require a real re-snapshot callback for that narrow case.
            allowed = GROUP_FINALIZATION_REASONS
            if ((exc.reason == "identity_lost" or retry_identity_lost)
                    and build_mode and resnapshot is not None):
                allowed = BUILD_GROUP_FINALIZATION_REASONS
            if exc.reason not in allowed and not retry_identity_lost:
                raise
            # A retry that observed identity_lost is never erased: if the
            # build-mode finalization proof cannot establish exact absence or
            # quiescence, fail closed as identity_lost, not measurement.
            if retry_identity_lost:
                exc = GuardExceeded("identity_lost")
            # A process-group build may finish while its controller is still
            # inspecting the image and preparing teardown. The observer may
            # recognize that natural finalization ONLY with a live, exact
            # controller plus a fresh trustworthy full-group absence/quiescence
            # proof. It never fabricates an RSS reading, releases a lease or
            # writes a receipt, and never relaxes the wall deadline.
            if not (controller_live and heartbeat_record is not None):
                raise
            # Conservative re-snapshot: group_absence_proven/group_quiesced
            # reject a partial snapshot, a reused leader carrying the bound
            # identity, any live bound-PGID member and an escaped descendant,
            # so no PID is ever signalled. The bounded re-read loop below is
            # the only source of fresh proof snapshots here.
            absence = None
            def proof_for(candidate, count):
                if group_absence_proven(bound, candidate):
                    return {"observed_absent": True,
                            "method": "process_group_absence_proven",
                            "resnapshot": True,
                            "finalization_resnapshots": count}
                proof = group_quiesced(bound, candidate)
                if proof:
                    return {"observed_absent": False,
                            "method": "process_group_quiesced",
                            "quiescent_zombies": proof.get("quiescent_zombies"),
                            "resnapshot": True,
                            "finalization_resnapshots": count}
                return None

            # Build-mode finalization may consume bounded fresh reads for a
            # direct identity_lost OR a repeated measurement gap: a fast COPY
            # group can still be tearing down while the observer samples a
            # transient missing RSS. Retry-origin identity_lost, pilot arms
            # and non-build groups keep the original fail-fast behaviour.
            bounded_finalization = (build_mode
                                    and exc.reason in BUILD_GROUP_FINALIZATION_REASONS
                                    and not retry_identity_lost)
            finalization_resnapshots = 0
            while True:
                if deadline_expired is not None and deadline_expired():
                    raise GuardExceeded("wall_limit")
                proof_table = resnapshot() if resnapshot is not None else table
                if deadline_expired is not None and deadline_expired():
                    raise GuardExceeded("wall_limit")
                if (controller_check is not None
                        and not controller_check(proof_table)):
                    raise exc
                # A fresh table may show the exact group still live and
                # measurable during a measurement gap. That is a real
                # observation, never a fabricated RSS value; only
                # verify_group_bound may produce a sample. A direct
                # identity_lost keeps its original proof-only finalization.
                if exc.reason == "measurement_unavailable" and not retry_identity_lost:
                    try:
                        measured = verify_group_bound(bound, proof_table)
                    except GuardExceeded as retry_exc:
                        if retry_exc.reason == "identity_lost":
                            retry_identity_lost = True
                        elif (retry_exc.reason not in BUILD_GROUP_FINALIZATION_REASONS
                              and retry_exc.reason != exc.reason):
                            raise retry_exc
                    else:
                        return dict(measured,
                                    observer_finalization_resnapshots=finalization_resnapshots)
                absence = proof_for(proof_table, finalization_resnapshots)
                if absence is not None:
                    break
                if (not bounded_finalization
                        or finalization_resnapshots >= NATURAL_EXIT_OBSERVER_RESNAPSHOT_LIMIT):
                    break
                finalization_resnapshots += 1
                time.sleep(0.05)
            if absence is None:
                if retry_identity_lost:
                    raise GuardExceeded("identity_lost")
                raise exc
            return {"state": "natural_exit", "rss": None, "members": 0,
                    "identity": None, "absence_proof": absence}
    cid = bound["cid"]
    if not isinstance(cid, str) or not binding.CID.fullmatch(cid):
        raise GuardExceeded("binding_unavailable")
    diagnosis = None
    absence_inspections = 2

    def fail(reason):
        exc = GuardExceeded(reason)
        if diagnosis is not None:
            exc.sample_diagnostic = diagnosis
        raise exc

    if first_pid is _UNSET:
        pid = binding.inspect_pid_if_live(cid, env)
    else:
        pid = first_pid
        # The sample was taken after `first_pid`, so this is the same CID's
        # second inspection: nothing may be measured or granted grace unless
        # it still names the identical init PID.
        second = binding.inspect_pid_if_live(cid, env)
        diagnosis = {"sample_after_inspect": True, "first_pid": pid,
                     "second_pid": second}

        if pid is None:
            if second is not None:
                fail("binding_unavailable")  # absence then reappearance
        elif second is None:
            # A PID that was live at the first inspection may have exited in
            # between. Accept it as natural exit only for a matching, freshly
            # verified live controller and only after a third inspection
            # proves two consecutive absences with no reappearance or drift.
            if not (controller_live and heartbeat_record is not None
                    and heartbeat_record.get("cid") == cid):
                fail("binding_unavailable")
            third = binding.inspect_pid_if_live(cid, env)
            diagnosis["third_pid"] = third
            diagnosis["natural_exit_after_live"] = True
            if third is not None:
                fail("identity_lost" if third != pid
                     else "binding_unavailable")
            pid = None
            absence_inspections = 3
        elif second != pid:
            fail("identity_lost")
    if pid is None:
        if not controller_live:
            fail("binding_unavailable")
        if first_pid is _UNSET and binding.inspect_pid_if_live(cid, env) is not None:
            fail("binding_unavailable")
        absence = {"observed_absent": True, "method": "exact_cid_inspect"}
        if diagnosis is not None:
            absence["inspections"] = absence_inspections
        observed = {"state": "natural_exit", "pid": None, "rss": None,
                    "members": 0, "identity": None, "absence_proof": absence}
        if diagnosis is not None:
            observed["sample_diagnostic"] = diagnosis
        return observed
    if bound.get("pid") is not None and int(bound["pid"]) != pid:
        fail("identity_lost")
    finger = bound.get("fingerprint")
    if not isinstance(finger, (list, tuple)) or len(finger) < 2:
        beat_cid = (heartbeat_record.get("cid")
                    if heartbeat_record is not None else None)
        cid_match = beat_cid == cid
        cid_unpublished = (beat_cid is None and heartbeat_record is not None)
        # Both published and unpublished CID binds share the same finite
        # durable-start grace; neither may wait indefinitely for a fingerprint.
        start = bound.get("durable_start")
        clock = wall if wall is not None else time.time
        within_grace = (isinstance(start, (int, float)) and math.isfinite(start)
                        and clock() - start <= startup_bind_grace)
        if (controller_live and heartbeat_record is not None
                and (cid_match or cid_unpublished) and within_grace
                and pid in table):
            observed = {"state": "pending_bind", "pid": pid, "rss": None,
                        "members": 0, "identity": None,
                        "pending_reason": ("heartbeat_cid_match"
                                           if cid_match
                                           else "startup_bind_grace")}
            if diagnosis is not None:
                observed["sample_diagnostic"] = diagnosis
            return observed
        fail("binding_unavailable")
    try:
        if bound.get("stable"):
            anchor = {"pid": pid, "fingerprint": list(finger),
                      "starttime": finger[0], "pid_ns": finger[1],
                      "cmdline_sha": bound.get("cmdline_sha"), "stable": True}
            observation = startup.observation(anchor, table)
            try:
                found = startup.locate(anchor, table, bound_pid=pid)
            except GuardExceeded as exc:
                exc.identity_observation = observation
                if diagnosis is not None:
                    exc.sample_diagnostic = diagnosis
                raise
        else:
            try:
                found = identity.locate(tuple(finger), table, bound_pid=pid)
            except GuardExceeded as exc:
                if diagnosis is not None:
                    exc.sample_diagnostic = diagnosis
                raise
            observation = None
        group = tree.members(table, found, tuple(finger))
        used = tree.rss_bytes(table, group)
    except GuardExceeded as exc:
        # A partial /proc read may affect the bound init or a short-lived
        # child. Never use an incomplete sample; require re-observation
        # of the SAME CID and controller within the original arm deadline.
        if (exc.reason != "measurement_unavailable" or not controller_live
                or heartbeat_record is None or heartbeat_record.get("cid") != cid
                or controller_check is None or resnapshot is None):
            raise
        for _ in range(rss_resnapshot):
            if deadline_expired is not None and deadline_expired():
                raise GuardExceeded("wall_limit")
            fresh_pid = binding.inspect_pid_if_live(cid, env)
            if fresh_pid is not None and fresh_pid != pid:
                raise GuardExceeded("identity_lost")
            fresh = resnapshot()
            if deadline_expired is not None and deadline_expired():
                raise GuardExceeded("wall_limit")
            if not controller_check(fresh):
                raise exc
            try:
                measured = verify_bound(
                    bound, env, fresh, heartbeat_record=heartbeat_record,
                    wall=wall, controller_live=True, first_pid=fresh_pid)
            except GuardExceeded as retry:
                if retry.reason != "measurement_unavailable":
                    raise
                exc = retry
                continue
            if deadline_expired is not None and deadline_expired():
                raise GuardExceeded("wall_limit")
            if not controller_check(fresh):
                raise exc
            return dict(measured, observer_rss_resnapshot=True)
        raise exc
    observed = {"pid": found, "rss": used,
                "members": len(group), "identity": observation}
    if diagnosis is not None:
        observed["sample_diagnostic"] = diagnosis
    return observed


# Available-space gating removed by Founder Intent 018. Benchmark execution
# and admission paths must not query filesystem capacity.


def teardown_if_owned(root, worker, cid, env, *, stop=None,
                      before_teardown=None):
    """Re-resolve ownership immediately before CID-only teardown.

    ``before_teardown`` persists the already-made fail-closed decision while
    ownership is still held, so a teardown/receipt race cannot erase it. It is
    called only after ownership is re-proven and before the destructive action.
    """
    current = bound_from_lease(root, worker, env)
    if current.get("state") != "bound" or current.get("cid") != cid:
        return {"action": "release_raced", "cid": cid, "teardown": None}
    if before_teardown is not None:
        before_teardown()
    terminate = stop if stop is not None else (
        lambda value: teardown.stop_verified_cid(env, value))
    try:
        proof = terminate(cid)
    except Exception as exc:
        return {"action": "teardown_failed", "cid": cid, "teardown": None,
                "teardown_error": str(exc)[:320]}
    return {"action": "teardown", "cid": cid, "teardown": proof}


def group_callbacks(bound):
    """Conservative proof callbacks for an exact bound process group."""
    return (lambda _pgid, table: group_still_owned(bound, table),
            lambda _pgid, table: group_absence_proven(bound, table))


def teardown_group_if_owned(root, worker, bound, env, *, stop=None,
                            cleanup=None, before_teardown=None,
                            snapshot=None):
    """Re-resolve group ownership before stopping it and reclaiming orphans."""
    current = bound_from_lease(root, worker, env)
    pgid = bound.get("pgid")
    if (current.get("state") != "bound_group"
            or current.get("pgid") != pgid
            or current.get("fingerprint") != bound.get("fingerprint")):
        return {"action": "release_raced", "cid": None, "teardown": None}
    if before_teardown is not None:
        before_teardown()
    verify, absent = group_callbacks(bound)
    take = snapshot if snapshot is not None else proc.snapshot
    terminate = stop if stop is not None else (
        lambda value: build.stop_group_by_id(value, snapshot=take,
                                              verify=verify, absent=absent))
    reclaim = cleanup if cleanup is not None else (
        lambda: orphans.reclaim_owned(
            env, graphroot_of(bound), bound.get("baseline_ids") or {},
            expected_base=bound.get("base_image"),
            base_layers=bound.get("base_layers") or [],
            command_fn=binding.command))
    try:
        proof = terminate(pgid)
        if reclaim is not None:
            proof["orphan_cleanup"] = reclaim()
    except Exception as exc:
        return {"action": "teardown_failed", "cid": None, "teardown": None,
                "teardown_error": str(exc)[:320]}
    return {"action": "teardown", "cid": None, "teardown": proof}


def graphroot_of(bound):
    """Pinned graphroot carried by a group lease, never inferred."""
    value = bound.get("graphroot")
    if not isinstance(value, str) or not value:
        raise GuardExceeded("binding_unavailable")
    return value


def _evidence(root, worker, *, reason, result, bound, observations, action,
              rss_limit):
    return {
        "schema": SCHEMA,
        "at_utc": time.time(),
        "worker": str(worker),
        "lease_state": bound.get("state"),
        "cid": bound.get("cid"),
        "process_group": bound.get("pgid"),
        "cid_source": bound.get("cid_source"),
        "durable_start": bound.get("durable_start"),
        "reason": reason,
        "result": result,
        "action": action["action"],
        "teardown": action.get("teardown"),
        "teardown_error": action.get("teardown_error"),
        "observations": observations,
        "rss_limit_bytes": rss_limit,
        "rss_upper_bound_bytes": RSS_UPPER_BOUND,
        "enforcement": "userspace_observed",
        "kernel_enforcement": False,
    }


def append_group_evidence(root, worker, *, reason, result, proof, observations=None):
    """Record a process-group teardown decision before any lease is closed."""
    event = _evidence(
        root, worker, reason=reason, result=result,
        bound={"state": "bound_group", "pgid": proof.get("process_group")},
        observations=observations or {},
        action={"action": "teardown", "cid": None, "teardown": proof},
        rss_limit=RSS_LIMIT)
    append_evidence(root, event)
    return event


def blocked_evidence(root, worker, reason, detail=None):
    """Record a blocked admission without ever claiming a successful outcome."""
    event = _evidence(root, worker, reason=reason, result="fail_closed",
                      bound={"state": "absent"},
                      observations={"detail": detail},
                      action={"action": "none", "cid": None, "teardown": None},
                      rss_limit=RSS_LIMIT)
    append_evidence(root, event)
    return event


def check_once(root, worker, *, storage_conf, graphroot, env=None,
               min_free=None, reserve=None,
               rss_limit=RSS_LIMIT, wall_seconds=DEFAULT_WALL_SECONDS,
               max_age=DEFAULT_HEARTBEAT_MAX_AGE, heartbeat_path=None,
               monotonic=None, wall_clock=None, snapshot=None, measure=None,
               stop=None, group_cleanup=None, namespace_cache=None,
               startup_bind_grace=DEFAULT_STARTUP_BIND_GRACE):
    """One independent observation of one active lease.

    The wall deadline comes from the lease's durable start, so restarting the
    watchdog cannot extend an arm. Every fail-closed decision is written to
    the evidence journal before it is raised. For a CID-bound lease the exact
    CID is inspected before the process sample; the same CID/PID is inspected
    again before the sample is used for measurement or a pending bind, so a
    PID issued during startup cannot be mistaken for identity drift or an
    orphan.

    Founder Intent 018: available-space checks are not part of admission or
    enforcement. min_free/reserve/measure are accepted for compatibility and
    ignored.
    """
    del min_free, reserve, measure
    mono = monotonic if monotonic is not None else time.monotonic
    wall = wall_clock if wall_clock is not None else time.time
    take = snapshot if snapshot is not None else proc.snapshot
    if rss_limit <= 0 or wall_seconds <= 0 or max_age <= 0:
        raise GuardExceeded("invalid_config")
    # Policy ceilings are absolute; a caller cannot relax them by injection.
    rss_limit = min(rss_limit, RSS_LIMIT)
    wall_seconds = min(wall_seconds, DEFAULT_WALL_SECONDS)
    pinned = pin_env(env, storage_conf=storage_conf)
    namespace_ok = False
    bound = {"state": "absent"}
    observations = {}
    failure = None
    reason = "observing"
    action = {"action": "none", "cid": None, "teardown": None}
    result = "observing"
    try:
        if heartbeat._namespace_verified(namespace_cache, graphroot, wall()):
            namespace_ok = True
        else:
            namespace_ok = bool(verify_namespace(pinned, graphroot))
            if isinstance(namespace_cache, dict):
                namespace_cache.clear()
                namespace_cache.update({"graphroot": str(graphroot),
                                        "verified_at": wall()})
        bound = bound_from_lease(root, worker, pinned)
        if bound["state"] == "unsupported":
            raise GuardExceeded("unsupported_lease")
        if (bound.get("state") == "bound_group"
                and bound.get("mode") == "build"
                and bound.get("graphroot") != graphroot):
            raise GuardExceeded("watchdog_unbound")
        start = bound.get("durable_start")
        if start is None:
            raise GuardExceeded("invalid_lease")
        if wall() - start >= wall_seconds:
            raise GuardExceeded("wall_limit")
        source = heartbeat_path or heartbeat.path(root, worker)
        sample_started = mono()
        beat = read_heartbeat(source, monotonic=mono, max_age=max_age,
                              worker=worker)
        if (bound.get("cid") is not None and beat.get("cid") is not None
                and beat["cid"] != bound["cid"]):
            raise GuardExceeded("identity_lost")
        observations["heartbeat"] = {
            "pid": beat["pid"], "cid": beat.get("cid"),
            "age_seconds": beat["age_seconds"]}
        # Verify the exact CID before any /proc sample is used for this arm.
        # The sample below must describe the process that inspection attests,
        # not a table captured while the container was still being issued.
        first_pid = _UNSET
        if bound["state"] == "bound":
            try:
                first_pid = binding.inspect_pid_if_live(bound["cid"], pinned)
            except GuardExceeded as exc:
                exc.sample_diagnostic = {
                    "sample_after_inspect": False,
                    "stage": "first_exact_cid_inspect"}
                raise
        table = take()
        observations["controller"] = observe_controller(beat, table)
        # An observed Z/X controller is a valid observation, not a live
        # witness. Apply the same liveness test to the first snapshot as the
        # fresh finalization proof uses, so a genuinely exited controller
        # fails closed instead of authorizing a natural exit.
        controller_live = controller_present(beat, table)
        if bound["state"] == "pending_group":
            if not namespace_ok or not controller_live:
                raise GuardExceeded("binding_unavailable")
            if wall() - start >= startup_bind_grace:
                raise GuardExceeded("binding_unavailable")
            observations["bound"] = {"state": "pending_group",
                                     "durable_start": start,
                                     "controller_pid": beat["pid"]}
        elif bound["state"] in ("bound", "bound_group"):
            try:
                kwargs = {}
                if first_pid is not _UNSET:
                    kwargs["first_pid"] = first_pid
                observations["bound"] = verify_bound(
                    bound, pinned, table, heartbeat_record=beat, wall=wall,
                    startup_bind_grace=startup_bind_grace,
                    controller_live=controller_live, resnapshot=take,
                    rss_resnapshot=BUILD_OBSERVER_RSS_RESNAPSHOT,
                    controller_check=lambda fresh: (
                        controller_present(beat, fresh)
                        and mono() - sample_started + beat["age_seconds"] <= max_age),
                    deadline_expired=lambda: wall() - start >= wall_seconds,
                    **kwargs)
            except GuardExceeded as exc:
                if getattr(exc, "identity_observation", None) is not None:
                    observations["bound"] = {
                        "state": "identity_failed",
                        "identity": exc.identity_observation}
                if getattr(exc, "sample_diagnostic", None) is not None:
                    observations["binding_sample"] = exc.sample_diagnostic
                if exc.measurement_detail is not None:
                    observations["measurement_detail"] = exc.measurement_detail
                raise
        else:
            observations["bound"] = {"state": bound["state"]}
        used = observations["bound"].get("rss")
        if used is not None and used > rss_limit:
            raise GuardExceeded("observed_rss_limit")
    except GuardExceeded as exc:
        failure = exc
        reason = exc.reason
        result = "fail_closed"
        if getattr(exc, "sample_diagnostic", None) is not None:
            observations.setdefault("binding_sample", exc.sample_diagnostic)
    except Exception as exc:
        # Inspection, journal or fsync failures are not clean observations.
        failure = GuardExceeded("inspection_unavailable")
        failure.__cause__ = exc
        reason = failure.reason
        result = "fail_closed"
    if failure is not None:
        # Persist the real limit/failure decision while ownership is still
        # held and BEFORE the destructive action. A controller writing its
        # receipt during teardown then always finds this evidence; it cannot
        # race ahead of a decision made only after the container was removed.
        decision_event = None

        def persist(hint):
            nonlocal decision_event
            decision_event = _evidence(root, worker, reason=reason, result=result,
                                       bound=bound, observations=observations,
                                       action=hint, rss_limit=rss_limit)
            append_evidence(root, decision_event)

        if namespace_ok and bound.get("state") == "bound":
            action = teardown_if_owned(
                root, worker, bound["cid"], pinned, stop=stop,
                before_teardown=lambda: persist(
                    {"action": "teardown", "cid": bound["cid"],
                     "teardown": None}))
        elif namespace_ok and bound.get("state") == "bound_group":
            action = teardown_group_if_owned(
                root, worker, bound, pinned, stop=stop,
                cleanup=group_cleanup, snapshot=take,
                before_teardown=lambda: persist(
                    {"action": "teardown", "cid": None,
                     "process_group": bound["pgid"], "teardown": None}))
        else:
            action = {"action": "none", "cid": bound.get("cid"),
                      "teardown": None}
        if action["action"] == "teardown_failed":
            # Append-only follow-up: the decision above already blocks a
            # success claim, this records why no proof was produced.
            append_evidence(root, _evidence(
                root, worker, reason=reason, result=result, bound=bound,
                observations=observations, action=action,
                rss_limit=rss_limit))
        elif action["action"] == "teardown" and bound.get("state") == "bound_group":
            # A group teardown has no client receipt to carry its proof, so the
            # independent journal records the actual group + orphan evidence.
            append_evidence(root, _evidence(
                root, worker, reason=reason, result=result, bound=bound,
                observations=observations, action=action,
                rss_limit=rss_limit))
        if decision_event is None:
            persist(action)
        # A failed observation withdraws readiness: a watchdog that just
        # failed closed must not unblock a future admission. A clean refusal
        # of an unsupported lease is the one exception; the observer is still
        # healthy and admission names the mode itself.
        if reason not in READINESS_PRESERVING_REASONS:
            heartbeat.withdraw(root, target=heartbeat.alive_path(root), wall=wall,
                               reason=reason)
        failure.identity_observation = observations.get("bound", {}).get("identity")
        failure.teardown = action.get("teardown")
        failure.evidence = decision_event
        failure.watchdog_result = {
            "schema": SCHEMA, "result": result, "reason": reason,
            "worker": str(worker), "cid": bound.get("cid"),
            "process_group": bound.get("pgid"),
            "action": action["action"], "teardown": action.get("teardown"),
            "evidence": str(evidence_path(root)),
            "enforcement": "userspace_observed", "kernel_enforcement": False}
        raise failure
    # Only a clean observation may advertise readiness. A stale or failed
    # watchdog that observes its own failure must never unblock admission.
    heartbeat.advertise(root, storage_conf=storage_conf, graphroot=graphroot,
                        env=env, wall=wall, namespace_cache=namespace_cache)
    return {"schema": SCHEMA, "result": result, "reason": reason,
            "worker": str(worker), "cid": bound.get("cid"),
            "lease_state": bound["state"], "enforcement": "userspace_observed",
            "kernel_enforcement": False}


def watch(root, worker, **kwargs):
    """Bounded single-lease loop, primarily for deterministic crash replay."""
    nap = kwargs.pop("sleep", None) or time.sleep
    interval = kwargs.pop("interval", DEFAULT_INTERVAL)
    while True:
        check_once(root, worker, **kwargs)
        nap(interval)


def supervise(root, *, storage_conf, graphroot, env=None, stop_path=None,
              ticks=None, sleep=None, interval=DEFAULT_INTERVAL, **kwargs):
    """Permanent service loop: discover and observe every active lease.

    STOP requests a boundary between arms. It never disables monitoring of a
    live arm; when no active lease remains, the watchdog keeps idling and
    advertising readiness so restart churn cannot make readiness stale.
    """
    nap = sleep if sleep is not None else time.sleep
    wall = kwargs.get("wall_clock") or time.time
    count = 0
    workers = []
    namespace_cache = kwargs.pop("namespace_cache", {})
    while ticks is None or count < ticks:
        workers = discover_workers(root)
        failed = False
        for worker in workers:
            try:
                check_once(root, worker, storage_conf=storage_conf,
                           graphroot=graphroot, env=env,
                           namespace_cache=namespace_cache, **kwargs)
            except GuardExceeded:
                failed = True
        if not workers and not failed:
            # Idle watchdogs keep advertising readiness so restart churn
            # cannot make the record stale. An observer that just failed
            # closed never re-advertises until a clean observation does.
            heartbeat.advertise(root, storage_conf=storage_conf,
                                graphroot=graphroot, env=env, wall=wall,
                                namespace_cache=namespace_cache)
        count += 1
        # Boundary requested: no new admissions should happen, but the service
        # stays alive to preserve readiness and observe any unexpected lease.
        if stop_path and Path(stop_path).exists() and not discover_workers(root):
            workers = []
        nap(interval)
    boundary = bool(stop_path and Path(stop_path).exists()
                   and not discover_workers(root))
    return {"result": "boundary" if boundary else "observing",
            "ticks": count, "workers": workers}


# Re-exported so admission and the CLI use one availability contract.
ping = heartbeat.ping
read_alive = heartbeat.read_alive
alive_path = heartbeat.alive_path
