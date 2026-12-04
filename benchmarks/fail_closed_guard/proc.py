"""Real /proc snapshot. Unavailable RSS stays None, never zero.

Each field is read independently. In particular, an unreadable ``status``
(VmRSS) must NOT discard an otherwise readable ``stat`` / ``ns/pid`` record:
the child keeps its structural identity (ppid, starttime, pid_ns) so
``tree.members`` still counts it and ``tree.rss_bytes`` fails closed with
``measurement_unavailable`` instead of silently dropping a large-RSS member.

For a proven-exited non-anchor member, ``stat`` is read a second time only
when VmRSS was unreadable, avoiding extra work for normal pilot snapshots. A
null VmRSS may be skipped only when both reads carry the same PID kernel
starttime and the later state proves Z/X/x exit. A live unreadable VmRSS is
never converted to zero.
"""
import hashlib
import os
from pathlib import Path
from . import pidfd_exit

EXIT_STATES = frozenset(("Z", "X", "x"))


def _stat(entry):
    """Return (state, ppid, pgid, starttime) from one /proc/<pid>/stat read."""
    raw = (entry / "stat").read_text()
    if int(raw.split(" ", 1)[0]) != int(entry.name):
        raise ValueError("stat PID differs from proc entry")
    after = raw.rsplit(")", 1)[1].split()
    return after[0], int(after[1]), int(after[2]), int(after[19])


def _missing_rss_stat(entry, first):
    """Diagnostic only: a later stat cannot authorize omission or zero RSS."""
    try:
        raw = (entry / "stat").read_text()
        if int(raw.split(" ", 1)[0]) != int(entry.name):
            raise ValueError("stat PID differs from proc entry")
        after = raw.rsplit(")", 1)[1].split()
        identity = (int(after[1]), int(after[2]), int(after[19]))
        if identity != first[1:]:
            return {"status": "identity_changed"}
        flags, threads, pages = int(after[6]), int(after[17]), int(after[21])
        if min(flags, threads, pages) < 0:
            raise ValueError("negative diagnostic field")
        return {"status": "observed", "state": after[0],
                "flags": flags, "num_threads": threads, "rss_pages": pages}
    except (OSError, ValueError, IndexError) as exc:
        return {"status": type(exc).__name__}


def _status_rss(entry):
    for line in (entry / "status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) == 3 and parts[1].isdigit() and parts[2] == "kB":
                return int(parts[1]) * 1024
            return None
    return None


def _reread_rss(entry, record, first, second):
    """One bounded reread, only for a still-identical, live task.

    Never turn a second missing/zero RSS, read error, PID reuse, namespace
    or cgroup change into a usable sample. Preserve the original membership.
    """
    if (record["status_error"] is not None or record["pid_ns"] is None
            or not record["cgroup"] or first[1:] != second[1:]
            or second[0] in EXIT_STATES):
        return
    record["rss_reread"] = "unavailable"
    try:
        rss = _status_rss(entry)
        if rss is None or rss <= 0:
            return
        third = _stat(entry)
        if (third[1:] != first[1:] or third[0] in EXIT_STATES
                or os.stat(entry / "ns" / "pid").st_ino != record["pid_ns"]
                or (entry / "cgroup").read_text().strip() != record["cgroup"]):
            record["rss_reread"] = "identity_changed"
            record["structural_unavailable"] = True
            return
        record["rss"] = rss
        record["state"] = third[0]
        record["rss_reread"] = "positive_same_identity"
    except (OSError, ValueError, IndexError) as exc:
        record["rss_reread"] = type(exc).__name__


def _record(entry):
    """Read one /proc entry, preserving every fact that could be read.

    ``structural_unavailable`` is True only when the immutable identity facts
    themselves could not be read; a null ``rss`` with intact identity is a
    measurement gap, not an identity gap, and is handled by ``tree.rss_bytes``.
    ``exit_proven`` is True only when a null VmRSS triggers a second stat read
    and both reads have the same starttime with a final Z/X/x state, so a
    reused PID or a live unreadable child can never be mistaken for an exited
    child. Readable RSS records pay no second stat read.
    """
    pid = int(entry.name)
    record = {"pid": pid, "ppid": None, "pgid": None,
              "starttime": None, "pid_ns": None, "cmdline_sha": None,
              "state": None, "exit_proven": False, "rss": None,
              "stat_first_error": None, "stat_second_error": None,
              "status_error": None, "cgroup": None,
              "structural_unavailable": False}
    first = None
    try:
        first = _stat(entry)
        state, ppid, pgid, start = first
        record["state"] = state
        record["ppid"] = ppid
        record["pgid"] = pgid  # stat field 5, exact process group
        record["starttime"] = start  # stat field 22
    except (OSError, ValueError, IndexError) as exc:
        record["stat_first_error"] = type(exc).__name__
    try:
        record["pid_ns"] = os.stat(entry / "ns" / "pid").st_ino
    except OSError as exc:
        record["pid_ns_error"] = type(exc).__name__
    try:
        record["cmdline_sha"] = hashlib.sha256(
            (entry / "cmdline").read_bytes()).hexdigest()
    except OSError as exc:
        record["cmdline_error"] = type(exc).__name__
    try:
        record["cgroup"] = (entry / "cgroup").read_text().strip()
    except OSError:
        pass
    fd = pidfd_exit.open_bound(entry, first, record, _stat)
    try:
        return _read_rss(entry, first, record, fd)
    finally:
        if fd is not None:
            os.close(fd)


def _read_rss(entry, first, record, fd):
    try:
        record["rss"] = _status_rss(entry)
    except OSError as exc:
        record["status_error"] = type(exc).__name__
    # Preserve the existing exact two-stat and positive-RSS-reread paths.
    # A prebound pidfd can independently prove a subsequently reaped task.
    if first is not None and record["rss"] is None:
        try:
            second = _stat(entry)
            if second[3] != first[3]:
                record["stat_second_error"] = "identity_changed"
                record["structural_unavailable"] = True
            else:
                record["state"] = second[0]
                record["exit_proven"] = (
                    second[0] in EXIT_STATES and record["pid_ns"] is not None
                    and record["status_error"] is None)
                if not record["exit_proven"]:
                    _reread_rss(entry, record, first, second)
        except (OSError, ValueError, IndexError) as exc:
            # Diagnostic only. No error class is an exit proof; a later probe
            # may not skip a live or ambiguous RSS observation.
            record["stat_second_error"] = type(exc).__name__
    if first is not None and record["rss"] is None and not record["exit_proven"]:
        record["missing_rss_stat"] = _missing_rss_stat(entry, first)
    if any(record[key] is None for key in ("ppid", "starttime", "pid_ns")):
        record["structural_unavailable"] = True
    if pidfd_exit.prove(fd, record):
        record["pidfd_exit_proven"] = True
    return record


def snapshot(root="/proc"):
    """Return {pid: record}; unreadable RSS is null, structural facts survive."""
    table = {}
    for entry in Path(root).iterdir():
        if not entry.name.isdecimal():
            continue
        pid = int(entry.name)
        try:
            table[pid] = _record(entry)
        except (OSError, ValueError, IndexError):
            table[pid] = {"pid": pid, "ppid": None, "pgid": None,
                          "starttime": None, "pid_ns": None,
                          "cmdline_sha": None, "state": None,
                          "exit_proven": False, "rss": None,
                          "stat_first_error": None, "stat_second_error": None,
                          "status_error": None, "cgroup": None,
                          "structural_unavailable": True}
    return table
