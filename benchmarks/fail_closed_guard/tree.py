"""Namespace-complete membership and conservative RSS summation."""
from .errors import GuardExceeded
from .proc import EXIT_STATES

# /proc/<pid>/stat field 3. A zombie has already released its resident pages;
# only a state positively read as Z may contribute a zero RSS observation.
ZOMBIE_STATE = "Z"


def descendants(table, root):
    members = {root}
    while True:
        extra = {pid for pid, record in table.items()
                 if record.get("ppid") in members and pid not in members}
        if not extra:
            return members
        members |= extra


def members(table, anchor_pid, finger=None):
    """Same-PID-namespace UNION PPID descendants of the bound init task.

    A child whose VmRSS was unreadable keeps its structural identity from
    ``proc.snapshot`` (ppid/starttime/pid_ns) and therefore remains in this
    set; ``rss_bytes`` then fails closed rather than hiding its RSS from the
    sum. A task whose structural identity could not be read at all cannot be
    excluded when it shares the bound container's cgroup, so that case fails
    closed too -- unrelated host processes (different cgroup) are ignored.
    """
    if anchor_pid not in table:
        raise GuardExceeded("identity_lost")
    anchor = table[anchor_pid]
    namespace = anchor.get("pid_ns")
    if namespace is None:
        raise GuardExceeded("measurement_unavailable")
    same_ns = {pid for pid, record in table.items()
               if record.get("pid_ns") == namespace}
    group = same_ns | descendants(table, anchor_pid)
    anchor_cgroup = anchor.get("cgroup")
    if anchor_cgroup:
        for pid, record in table.items():
            if pid in group or not record.get("structural_unavailable"):
                continue
            if record.get("cgroup") == anchor_cgroup:
                raise GuardExceeded("measurement_unavailable")
    return group


def rss_bytes(table, pids, *, allow_exited=False):
    """Conservative sum: only proven zombies may contribute zero RSS.

    Default (deployed guard) semantics are preserved: a null RSS from
    ``proc.snapshot`` stays a measurement gap, and the sole exception is a
    member whose ``state`` was actually read from /proc stat as ``Z``. A live,
    unreadable or ambiguous member keeps the sample ``measurement_unavailable``.

    ``allow_exited=True`` is the build-only launcher-tree exception for a
    short-lived compiler child that exits between the stat and status reads.
    It additionally requires the same-PID kernel starttime proof recorded by
    ``proc._record`` (``exit_proven``) and accepts final Z/X/x states. In that
    mode a missing table entry or PID mismatch also fails closed; no RSS is
    ever fabricated as a positive value.
    """
    total = 0
    measured = False
    for pid in pids:
        record = table.get(pid)
        if record is None:
            # Preserve legacy default skip; build samples must not omit any
            # requested pid because that would hide a lost observation.
            if allow_exited:
                raise GuardExceeded("measurement_unavailable")
            continue
        if record.get("pid") != pid:
            raise GuardExceeded("measurement_unavailable")
        value = record.get("rss")
        if value is None:
            build_proof = (
                record.get("exit_proven") is True
                and record.get("starttime") is not None
                and record.get("state") in EXIT_STATES)
            if record.get("state") == ZOMBIE_STATE and (not allow_exited or build_proof):
                value = 0
            elif allow_exited and build_proof:
                value = 0
            else:
                raise GuardExceeded("measurement_unavailable")
        total += value
        measured = True
    if not measured:
        raise GuardExceeded("measurement_unavailable")
    return total
