"""Bounded fresh-snapshot proof for fast COPY-group teardown.

Hermetic process tables only; no live worker, podman store, lease, STOP or
benchmark is touched. All fixtures use the real stable two-field binding
(starttime, pid_ns) of the failed COPY helper. The operator diagnostic showed
10/12 unrelated same-tick processes blocking absence in one snapshot and
vanishing in the next, so natural-exit teardown re-reads inside its existing
deadline without signalling while unverifiable. Unknown records and persistent
live or ambiguous groups still fail closed.
"""
import unittest
from unittest.mock import patch

from fail_closed_guard import build, watchdog
from fail_closed_guard.errors import TeardownError

PID = 616317
START = 474900000
NS = 4026532737
BOUND = {"state": "bound_group", "pid": PID, "pgid": PID,
         "fingerprint": [START, NS], "stable": True,
         "mode": "copy_overlay"}


def rec(pid, *, ppid=1, rss=1000, state="S", pgid=999, starttime=START,
        pid_ns=NS, exit_proven=False, unavailable=False):
    return {"pid": pid, "ppid": ppid, "pgid": pgid,
            "starttime": starttime, "pid_ns": pid_ns,
            "cmdline_sha": "build", "state": state,
            "exit_proven": exit_proven, "rss": rss,
            "cgroup": "0::/", "structural_unavailable": unavailable}


def leader():
    return rec(PID, ppid=1, rss=8626176, state="S", pgid=PID,
               starttime=START, pid_ns=NS)


def same_tick(count=10):
    return {7000 + i: rec(7000 + i, ppid=1, rss=4096, state="S",
                          pgid=900 + i, starttime=START, pid_ns=NS)
            for i in range(count)}


class BoundedResnapshotTest(unittest.TestCase):
    def run_stop(self, tables, *, timeout=0.5, natural_exit=True,
                 advance=True):
        verify, absent = watchdog.group_callbacks(BOUND)
        snapshots = []
        clock = {"now": 0.0}

        def take():
            table = tables[min(len(snapshots), len(tables) - 1)]
            snapshots.append(table)
            return table

        def nap(seconds):
            if advance:
                clock["now"] += seconds

        signals = []

        def killpg(pgid, sig):
            signals.append((pgid, sig))

        with patch("os.killpg", side_effect=killpg):
            try:
                proof = build.stop_group_by_id(
                    PID, snapshot=take, sleep=nap, clock=lambda: clock["now"],
                    timeout=timeout, verify=verify, absent=absent,
                    quiesced=lambda _pgid, table: watchdog.group_quiesced(
                        BOUND, table),
                    natural_exit=natural_exit)
            except TeardownError as exc:
                proof = "FAIL:" + str(exc)
        return proof, snapshots, signals, clock["now"]

    def test_real_stable_two_field_binding_verifies_exact_live_group(self):
        self.assertTrue(watchdog.group_still_owned(BOUND, {PID: leader()}))

    def test_transient_same_tick_processes_then_fresh_absence(self):
        proof, snaps, signals, elapsed = self.run_stop([same_tick(), {}])
        self.assertEqual(proof["method"], "natural_exit_absence_proven")
        self.assertEqual(len(snaps), 2)
        self.assertEqual(signals, [])
        self.assertLessEqual(elapsed, 0.5)

    def test_transient_same_tick_then_proven_quiescence(self):
        exited = {PID + 1: rec(PID + 1, ppid=PID, rss=None, state="X",
                               pgid=PID, exit_proven=True)}
        proof, _, signals, _ = self.run_stop([same_tick(), exited])
        self.assertEqual(proof["method"], "natural_exit_quiesced")
        self.assertEqual(signals, [])

    def test_unknown_record_never_becomes_absence(self):
        unknown = same_tick()
        unknown[7999] = rec(7999, rss=None, unavailable=True)
        proof, snaps, signals, elapsed = self.run_stop([unknown, unknown])
        self.assertEqual(proof, "FAIL:natural_exit_unproven")
        self.assertEqual(signals, [])
        self.assertGreater(len(snaps), 1)
        self.assertLessEqual(elapsed, 0.5)

    def test_persistent_ambiguous_same_tick_fails_closed_in_deadline(self):
        ambiguous = same_tick()
        proof, snaps, signals, elapsed = self.run_stop([ambiguous])
        self.assertEqual(proof, "FAIL:natural_exit_unproven")
        self.assertEqual(signals, [])
        self.assertLessEqual(elapsed, 0.5)
        self.assertLessEqual(len(snaps), 6)

    def test_persistent_live_bound_group_is_signalled_by_exact_pgid(self):
        proof, snaps, signals, _ = self.run_stop([{PID: leader()}, {}])
        self.assertEqual(proof["method"], "verified_exact_group")
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0][0], PID)
        # One initial snapshot, no resnapshot before the signal, then one
        # post-signal proof snapshot.
        self.assertEqual(len(snaps), 2)

    def test_no_resnapshot_without_real_exit_status(self):
        proof, snaps, signals, _ = self.run_stop(
            [same_tick(), {}], natural_exit=False)
        self.assertEqual(proof, "FAIL:identity_lost_before_signal")
        self.assertEqual(len(snaps), 1)
        self.assertEqual(signals, [])

    def test_frozen_clock_and_noop_sleep_still_terminate(self):
        proof, snaps, signals, elapsed = self.run_stop(
            [same_tick()], timeout=5, advance=False)
        self.assertEqual(proof, "FAIL:natural_exit_unproven")
        self.assertEqual(len(snaps), 1 + build.NATURAL_EXIT_RESNAPSHOT_LIMIT)
        self.assertEqual(elapsed, 0.0)
        self.assertEqual(signals, [])

    def test_deadline_is_not_extended_by_resnapshot(self):
        proof, snaps, signals, elapsed = self.run_stop(
            [same_tick()], timeout=0.2)
        self.assertEqual(proof, "FAIL:natural_exit_unproven")
        self.assertLessEqual(elapsed, 0.2)
        self.assertEqual(signals, [])
        self.assertLessEqual(len(snaps), 3)


if __name__ == "__main__":
    unittest.main()
