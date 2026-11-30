"""Build-only process snapshot exit-race regression tests.

The launcher-tree RSS sampler can observe a short-lived compiler child after
its ``stat`` read but before its ``status`` read. Such a child has a readable
kernel exit state and no VmRSS. The guard may ignore only these proven-exited
records with the exact same PID starttime; every live unreadable observation,
missing entry, PID mismatch and pilot sample must still fail closed.
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fail_closed_guard import build, proc, tree, watchdog
from fail_closed_guard.errors import GuardExceeded


def rec(pid, ppid=1, rss=1000, state="S", starttime=10, pid_ns=1,
        exit_proven=False, pgid=1, structural_unavailable=False):
    return {"pid": pid, "ppid": ppid, "pgid": pgid, "starttime": starttime,
            "pid_ns": pid_ns, "cmdline_sha": "c", "state": state,
            "exit_proven": exit_proven, "rss": rss, "cgroup": "0::/",
            "structural_unavailable": structural_unavailable}


class NaturalGroupTeardownTest(unittest.TestCase):
    def test_absent_group_proves_natural_exit_without_signal(self):
        proof = build.stop_group_by_id(
            100, snapshot=lambda: {}, sleep=lambda _: None, clock=lambda: 0.0,
            verify=lambda pgid, table: False,
            absent=lambda pgid, table: True, natural_exit=True)
        self.assertEqual(proof["method"], "natural_exit_absence_proven")
        self.assertTrue(proof["stopped"])

    def test_quiescent_group_proves_natural_exit_without_signal(self):
        proof = build.stop_group_by_id(
            100, snapshot=lambda: {}, sleep=lambda _: None, clock=lambda: 0.0,
            verify=lambda pgid, table: False,
            absent=lambda pgid, table: False,
            quiesced=lambda pgid, table: {"quiescent": True},
            natural_exit=True)
        self.assertEqual(proof["method"], "natural_exit_quiesced")

    def test_unproven_natural_exit_fails_closed(self):
        with self.assertRaises(Exception):
            build.stop_group_by_id(
                100, snapshot=lambda: {}, sleep=lambda _: None,
                clock=lambda: 0.0, verify=lambda pgid, table: False,
                absent=lambda pgid, table: False, natural_exit=True)

    def test_without_natural_exit_flag_still_signals_verified_group(self):
        signalled = []

        def kill(pgid, sig):
            signalled.append((pgid, sig))

        with patch("os.killpg", side_effect=kill):
            proof = build.stop_group_by_id(
                100, snapshot=lambda: {}, sleep=lambda _: None,
                clock=lambda: 0.0,
                verify=lambda pgid, table: not signalled,
                absent=lambda pgid, table: bool(signalled))
        self.assertEqual(signalled, [(100, 15)])
        self.assertTrue(proof["stopped"])


class BuildGroupBoundExitRaceTest(unittest.TestCase):
    def bound(self, *, build_mode=True):
        bound = {"state": "bound_group", "pid": 100, "pgid": 100,
                 "fingerprint": (10, 7, "c"), "stable": True}
        if build_mode:
            bound["mode"] = "copy_overlay"
        return bound

    def table(self, *, child_exited=True, leader_exited=False):
        child = rec(101, ppid=100, rss=None, pid_ns=7, pgid=100,
                    state="Z" if child_exited else "R",
                    exit_proven=child_exited)
        root = rec(100, rss=None if leader_exited else 1000, pid_ns=7,
                   pgid=100, state="Z" if leader_exited else "S",
                   exit_proven=leader_exited)
        return {100: root, 101: child}

    def test_build_group_accepts_only_proven_exited_children(self):
        observed = watchdog.verify_group_bound(
            self.bound(), self.table())
        self.assertEqual(observed["rss"], 1000)
        self.assertEqual(observed["members"], 2)

    def test_pilot_group_still_fails_closed_on_exited_child(self):
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_group_bound(self.bound(build_mode=False),
                                        self.table())
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_live_unreadable_child_never_becomes_zero(self):
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_group_bound(self.bound(),
                                        self.table(child_exited=False))
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_exited_group_leader_is_never_treated_as_measured(self):
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_group_bound(self.bound(),
                                        self.table(leader_exited=True))
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_independent_observer_natural_finalization_needs_proof(self):
        bound = self.bound()
        beat = {"schema": "watchdog-alive", "pid": 4242,
                "fingerprint": [7, 9], "cid": None}
        # A proven-quiescent group with a live controller, no fabricated RSS
        # and no lease release by the observer.
        quiesced = self.table(leader_exited=True)
        observed = watchdog.verify_bound(
            bound, {}, quiesced, controller_live=True, heartbeat_record=beat)
        self.assertEqual(observed["state"], "natural_exit")
        self.assertIsNone(observed["rss"])
        self.assertEqual(observed["absence_proof"]["method"],
                         "process_group_quiesced")
        # Without a live verified controller the same group stays fail-closed.
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(bound, {}, quiesced, controller_live=False,
                                  heartbeat_record=beat)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")
        # A live unreadable member is never converted to a natural exit.
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(bound, {}, self.table(child_exited=False),
                                  controller_live=True, heartbeat_record=beat)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_partial_snapshot_never_proves_quiescence(self):
        bound = self.bound()
        table = self.table(leader_exited=True)
        table[9999] = rec(9999, ppid=1, rss=None, state="R",
                          structural_unavailable=True, pid_ns=7, pgid=9999)
        self.assertFalse(watchdog.group_quiesced(bound, table))
        self.assertFalse(watchdog.group_absence_proven(bound, table))
        beat = {"schema": "watchdog-alive", "pid": 4242,
                "fingerprint": [7, 9], "cid": None}
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(bound, {}, table, controller_live=True,
                                  heartbeat_record=beat)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_pid_reuse_is_never_naturalized(self):
        bound = self.bound()
        table = self.table(leader_exited=True)
        table[100]["starttime"] = 999  # reused PID, not the bound leader
        beat = {"schema": "watchdog-alive", "pid": 4242,
                "fingerprint": [7, 9], "cid": None}
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(bound, {}, table, controller_live=True,
                                  heartbeat_record=beat)
        self.assertEqual(caught.exception.reason, "identity_lost")

    # --- natural-exit identity_lost race (real 22:34:42Z P1 receipt) --------
    # A fast COPY-only helper can exit and be reaped between the controller's
    # receipt and the observer's /proc read. startup.locate then raises
    # identity_lost, which used to fail closed and reject a successful receipt.
    # Finalization must require a live exact controller AND a fresh re-snapshot
    # proving the exact group absent/quiescent; no PID is ever signalled.

    def _identity_beat(self):
        return {"schema": "watchdog-alive", "pid": 4242,
                "fingerprint": [7, 9], "cid": None}

    def _reaped_stale(self):
        stale = self.table(leader_exited=True)
        del stale[100]  # bound leader gone -> startup.locate identity_lost
        return stale

    def test_reaped_leader_finalizes_on_fresh_exact_absence(self):
        observed = watchdog.verify_bound(
            self.bound(), {}, self._reaped_stale(), controller_live=True,
            heartbeat_record=self._identity_beat(), resnapshot=lambda: {})
        self.assertEqual(observed["state"], "natural_exit")
        self.assertIsNone(observed["rss"])
        self.assertEqual(observed["absence_proof"]["method"],
                         "process_group_absence_proven")
        self.assertTrue(observed["absence_proof"]["resnapshot"])

    def test_reaped_leader_finalizes_on_fresh_quiescence(self):
        # Re-snapshot still shows only bound-PGID zombies: quiescence, not
        # absence, is the conservative proof, and no RSS is fabricated.
        fresh = self.table(leader_exited=True)
        del fresh[100]  # leader reaped; child 101 remains a bound-PGID zombie
        observed = watchdog.verify_bound(
            self.bound(), {}, self._reaped_stale(), controller_live=True,
            heartbeat_record=self._identity_beat(), resnapshot=lambda: fresh)
        self.assertEqual(observed["state"], "natural_exit")
        self.assertEqual(observed["absence_proof"]["method"],
                         "process_group_quiesced")

    def test_identity_loss_finalization_requires_resnapshot(self):
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(
                self.bound(), {}, self._reaped_stale(), controller_live=True,
                heartbeat_record=self._identity_beat())
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_identity_loss_finalization_requires_live_controller(self):
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(
                self.bound(), {}, self._reaped_stale(), controller_live=False,
                heartbeat_record=self._identity_beat(), resnapshot=lambda: {})
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_reused_leader_on_resnapshot_never_naturalizes(self):
        fresh = self.table(leader_exited=True)
        fresh[100]["starttime"] = 999  # new PID owner, different kernel identity
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(
                self.bound(), {}, self._reaped_stale(), controller_live=True,
                heartbeat_record=self._identity_beat(),
                resnapshot=lambda: fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_leader_reappears_with_bound_identity_never_naturalizes(self):
        fresh = self.table()  # leader live again with exact bound identity
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(
                self.bound(), {}, self._reaped_stale(), controller_live=True,
                heartbeat_record=self._identity_beat(),
                resnapshot=lambda: fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_partial_resnapshot_never_naturalizes_identity_loss(self):
        fresh = {9999: rec(9999, ppid=1, rss=None, state="R",
                           structural_unavailable=True, pid_ns=7, pgid=9999)}
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(
                self.bound(), {}, self._reaped_stale(), controller_live=True,
                heartbeat_record=self._identity_beat(),
                resnapshot=lambda: fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_pilot_identity_loss_never_naturalizes(self):
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(
                self.bound(build_mode=False), {}, self._reaped_stale(),
                controller_live=True, heartbeat_record=self._identity_beat(),
                resnapshot=lambda: {})
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_identity_loss_finalization_signals_no_pid(self):
        signalled = []
        with patch("os.killpg", side_effect=lambda pgid, sig: signalled.append(
                (pgid, sig))):
            observed = watchdog.verify_bound(
                self.bound(), {}, self._reaped_stale(), controller_live=True,
                heartbeat_record=self._identity_beat(), resnapshot=lambda: {})
        self.assertEqual(observed["state"], "natural_exit")
        self.assertEqual(signalled, [])

    def test_independent_watchdog_verify_bound_build_group(self):
        observed = watchdog.verify_bound(self.bound(), {}, self.table())
        self.assertEqual(observed["rss"], 1000)
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.verify_bound(self.bound(build_mode=False), {},
                                  self.table())
        self.assertEqual(caught.exception.reason, "measurement_unavailable")


class BuildSnapshotExitRaceTest(unittest.TestCase):
    def test_live_unreadable_still_fails_with_build_exception_enabled(self):
        table = {100: rec(100, rss=1000, state="R"),
                 101: rec(101, ppid=100, rss=None, state="S")}
        with self.assertRaises(GuardExceeded) as caught:
            tree.rss_bytes(table, {100, 101}, allow_exited=True)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_unknown_or_unproven_state_still_fails(self):
        cases = [
            rec(101, ppid=100, rss=None, state="Z", exit_proven=False),
            rec(101, ppid=100, rss=None, state=None, exit_proven=True),
            rec(101, ppid=100, rss=None, state="Z", starttime=None,
                exit_proven=True),
        ]
        for child in cases:
            table = {100: rec(100, rss=1000), 101: child}
            with self.assertRaises(GuardExceeded) as caught:
                tree.rss_bytes(table, {100, 101}, allow_exited=True)
            self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_missing_root_or_pid_entry_fails_closed(self):
        table = {100: rec(100, rss=1000)}
        with self.assertRaises(GuardExceeded) as caught:
            tree.rss_bytes(table, {100, 101}, allow_exited=True)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")
        with self.assertRaises(GuardExceeded) as caught:
            tree.rss_bytes({101: rec(101, rss=1000)}, {100}, allow_exited=True)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_pid_mismatch_fails_closed(self):
        table = {100: rec(100, rss=1000),
                 101: rec(999, ppid=100, rss=None, state="Z",
                          exit_proven=True)}
        with self.assertRaises(GuardExceeded) as caught:
            tree.rss_bytes(table, {100, 101}, allow_exited=True)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_proven_zombie_is_ignored_only_for_build_samples(self):
        table = {100: rec(100, rss=1000),
                 101: rec(101, ppid=100, rss=None, state="Z",
                          exit_proven=True)}
        self.assertEqual(tree.rss_bytes(table, {100, 101},
                                        allow_exited=True), 1000)
        with self.assertRaises(GuardExceeded) as caught:
            tree.rss_bytes(table, {100, 101})
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_proven_dead_state_is_ignored_only_for_build_samples(self):
        for state in ("X", "x"):
            table = {100: rec(100, rss=500),
                     101: rec(101, ppid=100, rss=None, state=state,
                              exit_proven=True)}
            self.assertEqual(tree.rss_bytes(table, {100, 101},
                                            allow_exited=True), 500)

    def test_empty_build_sample_still_fails_closed(self):
        table = {100: rec(100, rss=None, state="Z", exit_proven=True)}
        with self.assertRaises(GuardExceeded) as caught:
            tree.rss_bytes(table, {100}, allow_exited=True)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_double_stat_proof_requires_same_pid_starttime(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "101"
            entry.mkdir()
            (entry / "stat").write_text("101 (x) S 1 1 0\n")
            (entry / "ns").mkdir()
            (entry / "ns" / "pid").write_text("")
            (entry / "cmdline").write_bytes(b"true\0")
            (entry / "cgroup").write_text("0::/\n")
            with patch.object(proc, "_stat", side_effect=[
                    ("S", 1, 1, 900), ("Z", 1, 1, 900)]):
                good = proc._record(entry)
            self.assertTrue(good["exit_proven"])
            self.assertEqual(good["starttime"], 900)
            with patch.object(proc, "_stat", side_effect=[
                    ("S", 1, 1, 900), ("Z", 1, 1, 901)]):
                reused = proc._record(entry)
            self.assertFalse(reused["exit_proven"])

    def test_root_rss_must_be_real_even_with_exited_child(self):
        table = {100: rec(100, rss=None, state="Z", exit_proven=True),
                 101: rec(101, ppid=100, rss=1000)}
        with patch.object(build.identity, "locate", return_value=100):
            with self.assertRaises(GuardExceeded) as caught:
                build.rss(table, {"fingerprint": (10, 1), "pid": 100})
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_root_rss_must_be_real_with_live_child(self):
        table = {100: rec(100, rss=None, state="S", exit_proven=False),
                 101: rec(101, ppid=100, rss=1000, state="S")}
        with patch.object(build.identity, "locate", return_value=100):
            with self.assertRaises(GuardExceeded) as caught:
                build.rss(table, {"fingerprint": (10, 1), "pid": 100})
        self.assertEqual(caught.exception.reason, "measurement_unavailable")

    def test_second_stat_read_only_for_null_rss(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "101"
            entry.mkdir()
            (entry / "stat").write_text("101 (x) S 1 1 0\n")
            (entry / "ns").mkdir()
            (entry / "ns" / "pid").write_text("")
            (entry / "cmdline").write_bytes(b"true\0")
            (entry / "status").write_text("Name:\tx\nVmRSS:\t4 kB\n")
            (entry / "cgroup").write_text("0::/\n")
            with patch.object(proc, "_stat",
                              side_effect=[("S", 1, 1, 900)]) as sampled:
                record = proc._record(entry)
            self.assertEqual(sampled.call_count, 1)
            self.assertEqual(record["rss"], 4096)
            self.assertFalse(record["exit_proven"])

    def test_build_rss_enables_exception_and_pilot_path_does_not(self):
        table = {100: rec(100, rss=1000),
                 101: rec(101, ppid=100, rss=None, state="Z",
                          exit_proven=True)}
        with patch.object(build.identity, "locate", return_value=100), \
             patch.object(build.tree, "descendants", return_value={100, 101}), \
             patch.object(build.tree, "rss_bytes", return_value=1000) as sampled:
            self.assertEqual(build.rss(table, {"fingerprint": (10, 1),
                                                "pid": 100}), 1000)
            sampled.assert_called_once_with(table, {100, 101},
                                            allow_exited=True,
                                            scope="member")
        with self.assertRaises(GuardExceeded):
            tree.rss_bytes(table, tree.descendants(table, 100))

    def test_bounded_sequential_spawn_reap_reproduces_configure_churn(self):
        parent = os.getpid()
        for _ in range(40):
            pid = os.fork()
            if pid == 0:
                os._exit(0)
            try:
                initial = proc._stat(Path("/proc") / str(pid))
                starttime = initial[3]
            except (OSError, ValueError, IndexError):
                starttime = None
            try:
                for _ in range(10):
                    table = proc.snapshot()
                    table[parent] = rec(parent, rss=1000)
                    record = table.get(pid)
                    if record is not None and record.get("rss") is None:
                        self.assertTrue(record["exit_proven"])
                        self.assertIn(record["state"], tree.EXIT_STATES)
                        if starttime is not None:
                            self.assertEqual(record["starttime"], starttime)
                    self.assertIsInstance(
                        tree.rss_bytes(table, {parent, pid},
                                       allow_exited=True), int)
            finally:
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass


if __name__ == "__main__":
    unittest.main()
