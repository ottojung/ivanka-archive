"""Available-space admission is removed by Founder Intent 018.

Benchmark execution and admission paths must not query filesystem capacity to
decide whether to start, continue, retry, or stop work. Actual I/O failures,
including ENOSPC, are handled by the operations that perform I/O; this module
must not gate on free space or reserve thresholds.
"""


def check_reserve(path, reserve_bytes, *, usage=None):
    """Compatibility no-op: free-space admission is intentionally removed."""
    return None
