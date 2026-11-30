"""Build-mode identity: no container CID, so bind the launcher tree."""
import os
import signal
import time

from . import identity, proc, tree
from .errors import GuardExceeded, TeardownError

# A natural-exit finalization may re-read a fast-changing /proc a bounded
# number of times. The elapsed teardown deadline stays binding; this cap also
# terminates callers whose injected clock or sleep does not advance (hermetic
# tests and stalled hosts). It never relaxes proof or authorizes a signal.
NATURAL_EXIT_RESNAPSHOT_LIMIT = 8


def bind_launcher(pid, snapshot=None):
    table = snapshot if snapshot is not None else proc.snapshot()
    record = table.get(pid)
    if record is None:
        raise GuardExceeded("binding_unavailable")
    return {"pid": pid, "pgid": pid,
            "fingerprint": identity.bind(record)}


def rss(table, binding):
    """Builds share the host PID namespace: use identity + PPID descendants."""
    pid = identity.locate(binding["fingerprint"], table,
                          bound_pid=binding.get("pid"))
    # The bound launcher is the root of the sampled tree. It must have a real
    # RSS observation; allowing exited children must never let the root itself
    # be skipped merely because a descendant still has a readable RSS.
    root = table.get(pid)
    detail = tree._failure_detail(pid, root, "root")
    if (root is None or root.get("pid") != pid
            or root.get("rss") is None):
        raise GuardExceeded("measurement_unavailable",
                            measurement_detail=detail)
    # Build-only: a short-lived compiler child may exit between /proc reads.
    # Drop only same-PID records whose two stat reads prove the same starttime
    # and a Z/X/x exit; a live child with unreadable VmRSS still fails closed.
    try:
        return tree.rss_bytes(table, tree.descendants(table, pid),
                              allow_exited=True, scope="member")
    except GuardExceeded as exc:
        if exc.measurement_detail is None:
            exc.measurement_detail = {"scope": "member"}
        raise


def stop_group(binding, proc_handle, timeout=5):
    """Signal the exact launcher process group, never a bare PID."""
    pgid = binding["pgid"]
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc_handle.wait(timeout=timeout)
    except Exception as exc:
        raise TeardownError("build_group_survived") from exc
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return {"process_group": pgid, "stopped": True}
    raise TeardownError("build_group_survived")


def stop_group_by_id(pgid, *, snapshot=None, sleep=None, clock=None,
                     timeout=5, verify=None, absent=None, quiesced=None,
                     natural_exit=False):
    """Signal only an exactly verified live group; prove absence conservatively.

    ``verify(pgid, table)`` must confirm the bound immutable identity before
    every signal and ``absent(pgid, table)`` must confirm it is gone before a
    proof is claimed. With either callback missing the call refuses, so a
    reused PGID is never signalled or reported as reaped.

    For a build whose launcher already reported a real non-None exit status,
    ``natural_exit`` allows a no-signal proof only when a full trustworthy
    snapshot proves the exact group absent, or ``quiesced`` proves only
    kernel-verified zombies remain. An escaped live descendant is still
    signalled after exact identity verification; an unproven group always
    fails closed.
    """
    pgid = int(pgid)
    if pgid <= 0 or verify is None or absent is None:
        raise TeardownError("identity_unverified")
    now = clock if clock is not None else time.monotonic
    nap = sleep if sleep is not None else time.sleep
    take = snapshot if snapshot is not None else proc.snapshot
    deadline = now() + timeout
    table = take()

    def proven_absent(current):
        # The bound identity/PGID absence predicate is keyed on immutable
        # facts. It must never turn an unreadable process record into proof
        # that the exact owned group is gone.
        return absent(pgid, current) and not any(
            isinstance(record, dict) and record.get("structural_unavailable")
            for record in current.values())

    def natural_proof(current):
        if natural_exit and proven_absent(current):
            return {"process_group": pgid, "stopped": True,
                    "method": "natural_exit_absence_proven",
                    "kernel_enforcement": False}
        if natural_exit and quiesced is not None and quiesced(pgid, current):
            return {"process_group": pgid, "stopped": True,
                    "method": "natural_exit_quiesced",
                    "kernel_enforcement": False}
        return None

    proof = natural_proof(table)
    if proof is None and natural_exit and not verify(pgid, table):
        # A fast helper can exit between /proc reads: unrelated same-tick
        # tasks visible in one snapshot may be gone in the next. Re-read
        # inside the SAME teardown deadline and a fixed re-read cap, without
        # any signal, until exact absence/quiescence is proved or the exact
        # group is found live. Persistent ambiguity and a still-live group
        # still fail closed.
        resnapshots = 0
        while (proof is None and resnapshots < NATURAL_EXIT_RESNAPSHOT_LIMIT
               and now() < deadline and not verify(pgid, table)):
            nap(min(0.1, max(0.0, deadline - now())))
            table = take()
            resnapshots += 1
            proof = natural_proof(table)
    if proof is not None:
        return proof
    if not verify(pgid, table):
        raise TeardownError("natural_exit_unproven" if natural_exit
                            else "identity_lost_before_signal")
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    while True:
        table = take()
        if absent(pgid, table) and not verify(pgid, table):
            return {"process_group": pgid, "stopped": True,
                    "method": "verified_exact_group", "kernel_enforcement": False}
        if now() >= deadline:
            raise TeardownError("build_group_survived")
        nap(min(0.1, max(0.0, deadline - now())))
