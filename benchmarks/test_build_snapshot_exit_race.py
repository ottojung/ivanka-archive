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

from fail_closed_guard import build, proc, tree
from fail_closed_guard.errors import GuardExceeded


def rec(pid, ppid=1, rss=1000, state="S", starttime=10, pid_ns=1,
        exit_proven=False):
    return {"pid": pid, "ppid": ppid, "pgid": 1, "starttime": starttime,
            "pid_ns": pid_ns, "cmdline_sha": "c", "state": state,
            "exit_proven": exit_proven, "rss": rss, "cgroup": "0::/",
            "structural_unavailable": False}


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
        # Upstream's deployed default already counts a positively read Z as
        # zero RSS; the build-only proof is the same-starttime exit addition.
        self.assertEqual(tree.rss_bytes(table, {100, 101}), 1000)

    def test_proven_dead_state_is_ignored_only_for_build_samples(self):
        for state in ("X", "x"):
            table = {100: rec(100, rss=500),
                     101: rec(101, ppid=100, rss=None, state=state,
                              exit_proven=True)}
            self.assertEqual(tree.rss_bytes(table, {100, 101},
                                            allow_exited=True), 500)

    def test_all_proven_zombie_build_sample_is_zero_not_missing(self):
        table = {100: rec(100, rss=None, state="Z", exit_proven=True)}
        self.assertEqual(tree.rss_bytes(table, {100}, allow_exited=True), 0)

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

    def test_build_rss_enables_exception_and_default_zombie_semantics(self):
        table = {100: rec(100, rss=1000),
                 101: rec(101, ppid=100, rss=None, state="Z",
                          exit_proven=True)}
        with patch.object(build.identity, "locate", return_value=100), \
             patch.object(build.tree, "descendants", return_value={100, 101}), \
             patch.object(build.tree, "rss_bytes", return_value=1000) as sampled:
            self.assertEqual(build.rss(table, {"fingerprint": (10, 1),
                                                "pid": 100}), 1000)
            sampled.assert_called_once_with(table, {100, 101},
                                            allow_exited=True)
        # Preserve upstream deployed semantics: a proven Z is zero RSS.
        self.assertEqual(tree.rss_bytes(table, tree.descendants(table, 100)),
                         1000)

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
