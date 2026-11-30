"""PX supervisor side of terminal STOP recovery (single shared consumer).

The s6 STOP wait path and the persistent supervisor both call the same
``fail_closed_guard.terminal.consume_all``; there is no second scanner or
policy here. Blocked reservations are deferred, so peers keep running.
"""
from pathlib import Path

from fail_closed_guard import terminal


def consume_records(root):
    return terminal.consume_all(Path(root))
