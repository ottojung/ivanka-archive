"""Namespace-complete membership and conservative RSS summation."""
from .errors import GuardExceeded
from .proc import EXIT_STATES

# Historical diagnostic field: a proven exited member is now validated
# by the stronger two-stat proof, not its state alone.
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


def failure_detail(pid, record, scope):
    """Structural-only evidence, never process arguments or read contents."""
    if record is None:
        return {"scope": scope, "pid": pid, "record_present": False}
    return {"scope": scope, "pid": pid, "record_present": True,
            "pid_field": record.get("pid"), "ppid": record.get("ppid"),
            "pgid": record.get("pgid"), "starttime": record.get("starttime"),
            "state": record.get("state"), "exit_proven": record.get("exit_proven"),
            "rss_present": record.get("rss") is not None,
            "rss_reread": record.get("rss_reread"),
            "missing_rss_stat": record.get("missing_rss_stat"),
            "pidfd_exit_proven": record.get("pidfd_exit_proven"),
            "stat_first_error": record.get("stat_first_error"),
            "stat_second_error": record.get("stat_second_error"),
            "status_error": record.get("status_error"),
            "pid_ns_present": record.get("pid_ns") is not None,
            "identity_hash_present": record.get("cmdline_sha") is not None,
            "structural_unavailable": record.get("structural_unavailable")}


def proven_exited_member(pid, record, anchor_pid):
    """Exact two-stat or prebound kernel pidfd exit of a non-anchor process."""
    identity = (anchor_pid is not None and pid != anchor_pid
                and record.get("pid") == pid and record.get("rss") is None
                and record.get("structural_unavailable") is False
                and type(record.get("starttime")) is int and record["starttime"] > 0
                and record.get("pid_ns") is not None and record.get("ppid") is not None)
    if not identity:
        return False
    if record.get("pidfd_exit_proven") is True:
        return (bool(record.get("cgroup")) and record.get("stat_first_error") is None
                and record.get("rss_reread") not in ("identity_changed", "PermissionError")
                and (record.get("missing_rss_stat") or {}).get("status") not in ("identity_changed", "PermissionError")
                and record.get("stat_second_error") in (None, "FileNotFoundError", "ProcessLookupError")
                and record.get("status_error") in (None, "FileNotFoundError", "ProcessLookupError"))
    return (record.get("exit_proven") is True and record.get("state") in EXIT_STATES
            and all(record.get(k) is None for k in
                    ("stat_first_error", "stat_second_error", "status_error")))


def rss_bytes(table, pids, *, anchor_pid=None):
    """Conservative sum over a complete same-snapshot member roster.

    A caller that has verified the exact anchor identity may omit only a
    non-anchor child with two matching stat reads proving exit. The anchor
    itself must have measured RSS. Missing entries, unproven zombies, live
    unreadable members and structurally ambiguous records fail closed.
    """
    pids = set(pids)
    if anchor_pid is not None:
        anchor = table.get(anchor_pid)
        if (anchor_pid not in pids or anchor is None
                or anchor.get("rss") is None or anchor.get("state") in EXIT_STATES):
            raise GuardExceeded("measurement_unavailable",
                                measurement_detail=failure_detail(anchor_pid, anchor, "anchor"))
    total = 0
    measured = False
    for pid in sorted(pids):
        record = table.get(pid)
        if (record is None or record.get("pid", pid) != pid
                or record.get("structural_unavailable") is True):
            raise GuardExceeded("measurement_unavailable",
                                measurement_detail=failure_detail(pid, record, "member"))
        value = record.get("rss")
        if value is None:
            if proven_exited_member(pid, record, anchor_pid):
                continue
            raise GuardExceeded("measurement_unavailable",
                                measurement_detail=failure_detail(pid, record, "member"))
        if type(value) is not int or value < 0:
            raise GuardExceeded("measurement_unavailable",
                                measurement_detail=failure_detail(pid, record, "member"))
        total += value
        measured = True
    if not measured:
        raise GuardExceeded("measurement_unavailable",
                            measurement_detail={"scope": "member", "empty_sample": True})
    return total
