"""Prospective exact non-anchor exit evidence; never synthesize RSS.

A pidfd is opened *before* observing RSS, and bound by a second exact stat
and namespace/cgroup read. Poll readiness can then prove termination even
if /proc/<pid>/stat vanishes. A descriptor opened after a sampling gap
cannot prove the identity of the departed process.
"""
import os
import ctypes
import select


def _opener():
    if hasattr(os, "pidfd_open"):
        return os.pidfd_open
    # The deployed uv CPython lacks os.pidfd_open; use the named libc API,
    # never a hard-coded syscall number. Unsupported libc stays fail-closed.
    try:
        function = ctypes.CDLL(None, use_errno=True).pidfd_open
    except AttributeError:
        return None
    function.argtypes = (ctypes.c_int, ctypes.c_uint)
    function.restype = ctypes.c_int

    def open_pidfd(pid, flags):
        fd = function(pid, flags)
        if fd < 0:
            number = ctypes.get_errno()
            raise OSError(number, os.strerror(number))
        return fd

    return open_pidfd


OPEN = _opener()


def open_bound(entry, first, record, stat_reader):
    """Only real procfs, stable structural identity, and supported pidfd API."""
    if (str(entry.parent) != "/proc" or first is None or not record.get("cgroup")
            or record.get("pid_ns") is None or first[0] in ("Z", "X", "x")
            or OPEN is None):
        return None
    fd = None
    try:
        fd = OPEN(int(entry.name), 0)
        second = stat_reader(entry)
        if (second[1:] != first[1:] or second[0] in ("Z", "X", "x")
                or os.stat(entry / "ns" / "pid").st_ino != record["pid_ns"]
                or (entry / "cgroup").read_text().strip() != record["cgroup"]):
            return None
        result, fd = fd, None
        return result
    except (OSError, ValueError, IndexError):
        return None
    finally:
        if fd is not None:
            os.close(fd)


def exited(fd):
    """Kernel reports POLLIN on exit; HUP alone and errors are not proof."""
    try:
        poller = select.poll()
        poller.register(fd, select.POLLIN)
        events = poller.poll(0)
        return (len(events) == 1 and events[0][0] == fd
                and bool(events[0][1] & select.POLLIN)
                and not bool(events[0][1] & (select.POLLERR | select.POLLNVAL)))
    except OSError:
        return False


def prove(fd, record):
    """Only missing RSS with an exact pre-observation binding can be omitted."""
    return (fd is not None and record.get("rss") is None
            and record.get("stat_first_error") is None
            and record.get("stat_second_error") in (None, "FileNotFoundError", "ProcessLookupError")
            and record.get("status_error") in (None, "FileNotFoundError", "ProcessLookupError")
            and record.get("rss_reread") not in ("identity_changed", "PermissionError")
            and (record.get("missing_rss_stat") or {}).get("status") not in ("identity_changed", "PermissionError")
            and record.get("structural_unavailable") is False and exited(fd))
