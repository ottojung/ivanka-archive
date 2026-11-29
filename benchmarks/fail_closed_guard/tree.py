"""Namespace-complete membership and conservative RSS summation."""
from .errors import GuardExceeded
from .proc import EXIT_STATES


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
    """Conservative sum: one unreadable/null RSS makes the whole sample null.

    ``allow_exited`` is for the build-only launcher-tree sampler. A child that
    exited between the ``stat`` and ``status`` reads can leave a readable
    structural record with a null VmRSS. It is skipped only when two stat reads
    proved the exact same PID starttime and a final Z/X/x state. A missing
    table entry, PID mismatch, missing starttime, live unreadable VmRSS or any
    pilot sample still raises ``measurement_unavailable``.
    """
    values = []
    for pid in pids:
        # The caller derived pids from this same snapshot table. A missing
        # entry is a lost observation, never a zero-byte process.
        record = table.get(pid)
        if record is None or record.get("pid") != pid:
            raise GuardExceeded("measurement_unavailable")
        value = record.get("rss")
        if value is None:
            if (allow_exited and record.get("exit_proven") is True
                    and record.get("starttime") is not None
                    and record.get("state") in EXIT_STATES):
                continue
            raise GuardExceeded("measurement_unavailable")
        values.append(value)
    if not values:
        raise GuardExceeded("measurement_unavailable")
    return sum(values)
