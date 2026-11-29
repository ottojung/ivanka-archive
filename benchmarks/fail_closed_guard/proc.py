"""Real /proc snapshot. Unavailable RSS stays None, never zero.

Each field is read independently. In particular, an unreadable ``status``
(VmRSS) must NOT discard an otherwise readable ``stat`` / ``ns/pid`` record:
the child keeps its structural identity (ppid, starttime, pid_ns) so
``tree.members`` still counts it and ``tree.rss_bytes`` fails closed with
``measurement_unavailable`` instead of silently dropping a large-RSS member.

The ``stat`` process state (field 3) is preserved as well. A member can only
be treated as holding zero RSS when that field was actually read as ``Z``;
an absent or unreadable state never turns a null RSS into a zero observation.

For the build-only exit-race exception, ``stat`` is read a second time only
when VmRSS was unreadable, avoiding extra work for normal snapshots. A null
VmRSS may be skipped only when both reads carry the same PID kernel starttime
and the later state proves Z/X/x exit. A live unreadable VmRSS is never
converted to zero.
"""
import hashlib
import os
from pathlib import Path

EXIT_STATES = frozenset(("Z", "X", "x"))


def _stat(entry):
    """Return (state, ppid, pgid, starttime) from one /proc/<pid>/stat read."""
    after = (entry / "stat").read_text().rsplit(")", 1)[1].split()
    return after[0], int(after[1]), int(after[2]), int(after[19])


def _record(entry):
    """Read one /proc entry, preserving every fact that could be read.

    ``structural_unavailable`` is True only when the immutable identity facts
    themselves could not be read; a null ``rss`` with intact identity is a
    measurement gap, not an identity gap, and is handled by ``tree.rss_bytes``.
    ``state`` is the /proc stat field 3 and is only populated when that same
    stat record was parsed successfully; it is a diagnostic of a proven
    zombie, never a substitute for a readable RSS sample.
    ``exit_proven`` is True only when a null VmRSS triggers a second stat read
    and both reads have the same starttime with a final Z/X/x state, so a
    reused PID or a live unreadable child cannot be mistaken for an exited
    child. Readable RSS records pay no second stat read.
    """
    pid = int(entry.name)
    record = {"pid": pid, "ppid": None, "pgid": None,
              "starttime": None, "pid_ns": None, "cmdline_sha": None,
              "rss": None, "cgroup": None, "state": None,
              "exit_proven": False, "structural_unavailable": False}
    first = None
    try:
        first = _stat(entry)
        state, ppid, pgid, start = first
        record["state"] = state
        record["ppid"] = ppid
        record["pgid"] = pgid  # stat field 5, exact process group
        record["starttime"] = start  # stat field 22
    except (OSError, ValueError, IndexError):
        pass
    try:
        record["pid_ns"] = os.stat(entry / "ns" / "pid").st_ino
    except OSError:
        pass
    try:
        record["cmdline_sha"] = hashlib.sha256(
            (entry / "cmdline").read_bytes()).hexdigest()
    except OSError:
        pass
    try:
        for line in (entry / "status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    record["rss"] = int(parts[1]) * 1024
                break
    except OSError:
        pass
    try:
        record["cgroup"] = (entry / "cgroup").read_text().strip()
    except OSError:
        pass
    if first is not None and record["rss"] is None:
        try:
            second = _stat(entry)
            record["state"] = second[0]
            if second[3] == first[3] and record["pid"] == pid:
                record["exit_proven"] = second[0] in EXIT_STATES
        except (OSError, ValueError, IndexError):
            pass
    if any(record[key] is None for key in ("ppid", "starttime", "pid_ns")):
        record["structural_unavailable"] = True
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
                          "cmdline_sha": None, "rss": None, "cgroup": None,
                          "state": None, "exit_proven": False,
                          "structural_unavailable": True}
    return table
