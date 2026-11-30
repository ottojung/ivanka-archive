"""Observer-side bounded RSS resampling and re-snapshot controller checks.

Generic, nonclinical process fixtures only. No live PX, container, lease,
STOP, receipt or journal is touched. The observer may resample a transient
build VmRSS gap within the original wall budget, but it re-verifies the exact
live controller on every fresh snapshot, never retries identity drift, and
never relaxes fail-closed on a persistent gap. A PID reused by an unrelated
process with different kernel identity AND PGID is safe exact absence, while
a reuse that keeps the bound identity or PGID is never treated as absence.
"""
import unittest

from fail_closed_guard import watchdog
from fail_closed_guard.errors import GuardExceeded


def rec(pid, ppid=1, rss=1000, state="S", starttime=10, pid_ns=7,
        exit_proven=False, pgid=100):
    return {"pid": pid, "ppid": ppid, "pgid": pgid, "starttime": starttime,
            "pid_ns": pid_ns, "cmdline_sha": "c", "state": state,
            "exit_proven": exit_proven, "rss": rss, "cgroup": "0::/",
            "structural_unavailable": False}


class ObserverRssResnapshotTest(unittest.TestCase):
    def bound(self, *, build_mode=True):
        bound = {"state": "bound_group", "pid": 100, "pgid": 100,
                 "fingerprint": (10, 7, "c"), "stable": True}
        if build_mode:
            bound["mode"] = "copy_overlay"
        return bound

    def beat(self):
        return {"schema": "watchdog-alive", "pid": 4242,
                "fingerprint": [7, 9], "cid": None}

    def controller(self):
        return rec(4242, ppid=1, rss=1000, starttime=7, pid_ns=9, pgid=4242)

    def gap_table(self):
        # Live child with no VmRSS: a genuine measurement_unavailable.
        return {100: rec(100, rss=2000),
                101: rec(101, ppid=100, rss=None, state="R"),
                4242: self.controller()}

    def good_table(self):
        return {100: rec(100, rss=2000),
                101: rec(101, ppid=100, rss=3000, state="R"),
                4242: self.controller()}

    def reaped_stale(self):
        # Bound leader gone -> startup.locate raises identity_lost.
        return {101: rec(101, ppid=100, rss=None, state="Z", exit_proven=True),
                4242: self.controller()}

    def check(self, bound, table, fresh, **kwargs):
        opts = {"controller_live": True, "heartbeat_record": self.beat(),
                "resnapshot": lambda: fresh,
                "rss_resnapshot": 3,
                "controller_check": lambda t: watchdog.controller_present(
                    self.beat(), t)}
        opts.update(kwargs)
        return watchdog.verify_bound(bound, {}, table, **opts)

    def test_transient_vmrss_gap_resampled_within_same_budget(self):
        observed = self.check(self.bound(), self.gap_table(), self.good_table())
        self.assertEqual(observed["rss"], 5000)
        self.assertTrue(observed["observer_rss_resnapshot"])

    def test_persistent_gap_fails_closed_after_bounded_retries(self):
        calls = []

        def snapshot():
            calls.append(1)
            return self.gap_table()

        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.gap_table(), self.gap_table(),
                       resnapshot=snapshot)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")
        # Three RSS retries plus the bounded build-mode finalization reads.
        self.assertGreater(len(calls), 3)
        self.assertLessEqual(
            len(calls), 3 + watchdog.NATURAL_EXIT_OBSERVER_RESNAPSHOT_LIMIT + 1)

    def test_expired_deadline_prevents_any_retry(self):
        calls = []
        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.gap_table(), self.good_table(),
                       resnapshot=lambda: (calls.append(1), self.good_table())[1],
                       deadline_expired=lambda: True)
        self.assertEqual(caught.exception.reason, "wall_limit")
        self.assertEqual(calls, [])

    def test_identity_drift_during_retry_never_retried(self):
        calls = []

        def snapshot():
            calls.append(1)
            drifted = self.good_table()
            drifted[100]["starttime"] = 999  # reused bound leader
            return drifted

        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.gap_table(), self.gap_table(),
                       resnapshot=snapshot)
        self.assertEqual(caught.exception.reason, "identity_lost")
        # One retry sample observed identity_lost; the proof snapshot could not
        # establish exact absence/quiescence, so the violation is not erased.
        self.assertEqual(len(calls), 2)

    def test_pilot_gap_is_never_resampled(self):
        calls = []
        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(build_mode=False), self.gap_table(),
                       self.good_table(),
                       resnapshot=lambda: (calls.append(1), self.good_table())[1])
        self.assertEqual(caught.exception.reason, "measurement_unavailable")
        # Only the finalization proof snapshot; build-only retry is disabled.
        self.assertEqual(calls, [1])

    def test_controller_absent_on_resnapshot_fails_closed(self):
        fresh = {101: rec(101, ppid=100, rss=None, state="Z", exit_proven=True)}
        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.reaped_stale(), fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_controller_drift_on_resnapshot_fails_closed(self):
        fresh = {101: rec(101, ppid=100, rss=None, state="Z", exit_proven=True),
                 4242: rec(4242, starttime=999, pid_ns=9, pgid=4242)}
        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.reaped_stale(), fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_controller_reverified_on_rss_resnapshot(self):
        fresh = self.good_table()
        del fresh[4242]
        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.gap_table(), fresh)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")


    def test_zombie_controller_on_resnapshot_fails_closed(self):
        fresh = {101: rec(101, ppid=100, rss=None, state="Z", exit_proven=True),
                 4242: rec(4242, starttime=7, pid_ns=9, pgid=4242,
                           state="Z", exit_proven=True)}
        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.reaped_stale(), fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_zombie_controller_on_rss_retry_fails_closed(self):
        fresh = self.good_table()
        fresh[4242] = rec(4242, starttime=7, pid_ns=9, pgid=4242,
                          state="Z", exit_proven=True)
        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.gap_table(), fresh)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_retry_identity_lost_not_erased_by_finalization(self):
        # Retry sees identity_lost (reused leader, same PGID -> not absence).
        # Finalization must not convert that into natural_exit.
        calls = []

        def snapshot():
            calls.append(1)
            return {100: rec(100, starttime=999, pid_ns=7, pgid=100, rss=1000),
                    4242: self.controller()}

        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.gap_table(), self.gap_table(),
                       resnapshot=snapshot)
        self.assertEqual(caught.exception.reason, "identity_lost")
        self.assertEqual(len(calls), 2)  # retry sample + proof snapshot

    def test_deadline_after_fresh_snapshot_rejects_complete_sample(self):
        calls = []
        expired = {"value": False}

        def deadline():
            return expired["value"]

        def snapshot():
            calls.append(1)
            expired["value"] = True  # expires once a fresh sample is taken
            return self.good_table()

        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.gap_table(), self.good_table(),
                       resnapshot=snapshot, deadline_expired=deadline)
        self.assertEqual(caught.exception.reason, "wall_limit")
        self.assertEqual(len(calls), 1)

    def test_deadline_after_finalization_resnapshot_fails_closed(self):
        calls = []
        expired = {"value": False}

        def deadline():
            return expired["value"]

        def snapshot():
            calls.append(1)
            expired["value"] = True
            return {4242: self.controller()}  # would be absence

        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.reaped_stale(),
                       {4242: self.controller()},
                       resnapshot=snapshot, deadline_expired=deadline)
        self.assertEqual(caught.exception.reason, "wall_limit")
        self.assertEqual(len(calls), 1)

    def test_retry_identity_lost_reason_preserved_when_controller_missing(self):
        # Review reproduction: retry observes identity_lost, finalization cannot
        # prove absence and controller is absent on proof snapshot. The raised
        # reason must remain identity_lost, never the original measurement gap.
        calls = []

        def snapshot():
            calls.append(len(calls))
            if calls[-1] == 0:
                return {100: rec(100, starttime=999, pid_ns=7, pgid=100, rss=1000),
                        4242: self.controller()}
            return {100: rec(100, starttime=999, pid_ns=7, pgid=100, rss=1000)}

        with self.assertRaises(GuardExceeded) as caught:
            self.check(self.bound(), self.gap_table(), self.gap_table(),
                       resnapshot=snapshot)
        self.assertEqual(caught.exception.reason, "identity_lost")
        self.assertEqual(len(calls), 2)


class ReusedLeaderAbsenceTest(unittest.TestCase):
    """Distinguish safe exact absence from ambiguous PID reuse."""

    def bound(self):
        return {"state": "bound_group", "pid": 100, "pgid": 100,
                "fingerprint": (10, 7, "c"), "stable": True,
                "mode": "copy_overlay"}

    def beat(self):
        return {"schema": "watchdog-alive", "pid": 4242,
                "fingerprint": [7, 9], "cid": None}

    def controller(self):
        return rec(4242, ppid=1, rss=1000, starttime=7, pid_ns=9, pgid=4242)

    def stale(self):
        return {101: rec(101, ppid=100, rss=None, state="Z", exit_proven=True),
                4242: self.controller()}

    def observe(self, fresh):
        return watchdog.verify_bound(
            self.bound(), {}, self.stale(), controller_live=True,
            heartbeat_record=self.beat(), resnapshot=lambda: fresh,
            controller_check=lambda t: watchdog.controller_present(
                self.beat(), t))

    def test_reused_pid_different_identity_and_pgid_is_safe_absence(self):
        fresh = {100: rec(100, starttime=999, pid_ns=7, pgid=999, rss=1000),
                 4242: self.controller()}
        self.assertTrue(watchdog.group_absent(self.bound(), fresh))
        observed = self.observe(fresh)
        self.assertEqual(observed["state"], "natural_exit")
        self.assertEqual(observed["absence_proof"]["method"],
                         "process_group_absence_proven")

    def test_reused_pid_same_pgid_is_never_absence(self):
        fresh = {100: rec(100, starttime=999, pid_ns=7, pgid=100, rss=1000),
                 4242: self.controller()}
        self.assertFalse(watchdog.group_absent(self.bound(), fresh))
        with self.assertRaises(GuardExceeded) as caught:
            self.observe(fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_bound_identity_still_present_is_never_absence(self):
        fresh = {100: rec(100, starttime=10, pid_ns=7, pgid=999, rss=1000),
                 4242: self.controller()}
        self.assertFalse(watchdog.group_absent(self.bound(), fresh))
        with self.assertRaises(GuardExceeded) as caught:
            self.observe(fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

if __name__ == "__main__":
    unittest.main()
