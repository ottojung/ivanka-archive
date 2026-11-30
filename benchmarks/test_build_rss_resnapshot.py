"""Bounded build-only RSS resnapshot regression tests.

A transient member RSS gap may be retried with a fresh /proc snapshot within
the same wall budget. A persistent gap, identity change, wall expiry, or any
pilot measurement failure still fails closed. No capacity query is used.
"""
import unittest
from unittest.mock import patch

from fail_closed_guard import build, watch
from fail_closed_guard.errors import GuardExceeded


def rec(pid, ppid=1, rss=1000, state="S", starttime=10, pid_ns=1,
        exit_proven=False, pgid=1):
    return {"pid": pid, "ppid": ppid, "pgid": pgid, "starttime": starttime,
            "pid_ns": pid_ns, "cmdline_sha": "c", "state": state,
            "exit_proven": exit_proven, "rss": rss, "cgroup": "0::/",
            "stat_first_error": None, "stat_second_error": None,
            "status_error": None, "structural_unavailable": False}


class ResnapshotTest(unittest.TestCase):
    def binding(self):
        return {"cid": None, "pid": 100, "pgid": 100,
                "fingerprint": (10, 1, "c")}

    def run_watch(self, tables, *, rss_retry=3, wall_seconds=10,
                  running_states=None):
        calls = {"n": 0}

        def snapshot():
            idx = min(calls["n"], len(tables) - 1)
            calls["n"] += 1
            return tables[idx]

        def stop(_cid):
            return {"cid": None, "process_group": 100, "stopped": True}

        states = list(running_states or [True, False])
        def running():
            return states.pop(0) if len(states) > 1 else states[0]

        with patch.object(build.identity, "locate", return_value=100):
            return watch.watch_bound(
                self.binding(), limit=10**9, wall_seconds=wall_seconds,
                running=running, snapshot=snapshot, measure=lambda: True,
                stop=stop, clock=lambda: 0.0, sleep=lambda _: None,
                rss_fn=lambda table, binding: build.rss(table, binding),
                rss_retry=rss_retry, start=0.0)

    def test_transient_member_gap_is_resampled_within_same_budget(self):
        good = {100: rec(100, rss=2000, pgid=100),
                101: rec(101, ppid=100, rss=1000, pgid=100)}
        gap = {100: rec(100, rss=2000, pgid=100),
               101: rec(101, ppid=100, rss=None, state="R", pgid=100)}
        result = self.run_watch([gap, good], running_states=[True]*8 + [False])
        self.assertEqual(result["peak_rss"], 3000)
        self.assertEqual(result.get("rss_resnapshot_retries"), 1)

    def test_persistent_member_gap_fails_closed_after_bounded_retries(self):
        gap = {100: rec(100, rss=2000, pgid=100),
               101: rec(101, ppid=100, rss=None, state="R", pgid=100)}
        with self.assertRaises(GuardExceeded) as caught:
            self.run_watch([gap], rss_retry=2, running_states=[True])
        self.assertEqual(caught.exception.reason, "measurement_unavailable")
        self.assertTrue(caught.exception.guard_result["teardown"]["stopped"])

    def test_wall_expiry_during_retry_fails_closed(self):
        gap = {100: rec(100, rss=2000, pgid=100),
               101: rec(101, ppid=100, rss=None, state="R", pgid=100)}
        now = {"t": 0.0}
        def tick():
            now["t"] += 6.0
            return now["t"]
        def stop(_cid):
            return {"cid": None, "process_group": 100, "stopped": True}
        with self.assertRaises(GuardExceeded) as caught:
            watch.watch_bound(
                self.binding(), limit=10**9, wall_seconds=5,
                running=lambda: True, snapshot=lambda: gap,
                measure=lambda: True, stop=stop, clock=tick,
                sleep=lambda _: None,
                rss_fn=lambda table, binding: build.rss(table, binding),
                rss_retry=3, start=0.0)
        self.assertIn(caught.exception.reason, ("wall_limit", "measurement_unavailable"))

    def test_identity_change_is_never_retried_or_accepted(self):
        calls = []
        def fail_identity(table, binding):
            calls.append(1)
            raise GuardExceeded("identity_lost")
        def stop(_cid):
            return {"cid": None, "process_group": 100, "stopped": True}
        with self.assertRaises(GuardExceeded) as caught:
            watch.watch_bound(
                self.binding(), limit=10**9, wall_seconds=10,
                running=lambda: True, snapshot=lambda: {}, measure=lambda: True,
                stop=stop, clock=lambda: 0.0, sleep=lambda _: None,
                rss_fn=fail_identity, rss_retry=3, start=0.0)
        self.assertEqual(caught.exception.reason, "identity_lost")
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
