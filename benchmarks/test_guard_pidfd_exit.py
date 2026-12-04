"""Pre-observation pidfd binding never turns an unreadable live task into zero."""
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from fail_closed_guard import pidfd_exit, proc, tree
from fail_closed_guard.errors import GuardExceeded
from benchmarks.test_guard_proven_exited_member import record


class PidfdExitTests(unittest.TestCase):
    def test_real_pidfd_exit_only_after_bound_child_exits(self):
        if pidfd_exit.OPEN is None:
            self.skipTest("no pidfd API")
        with subprocess.Popen(["sleep", "30"]) as child:
            entry = Path("/proc") / str(child.pid)
            first = proc._stat(entry)
            r = dict(pid_ns=os.stat(entry / "ns/pid").st_ino,
                     cgroup=(entry / "cgroup").read_text().strip())
            fd = pidfd_exit.open_bound(entry, first, r, proc._stat)
            try:
                if fd is None:
                    self.skipTest("pidfd unavailable in test environment")
                self.assertFalse(pidfd_exit.exited(fd))
                child.terminate()
                child.wait(timeout=5)
                self.assertTrue(pidfd_exit.exited(fd))
                self.assertFalse(entry.exists())
            finally:
                if fd is not None:
                    os.close(fd)
                if child.poll() is None:
                    child.terminate()

    def test_binding_rejects_wrong_identity_and_closes_descriptor(self):
        entry = Path("/proc/100")
        with patch.object(pidfd_exit, "OPEN", return_value=17), \
             patch.object(pidfd_exit.os, "close") as close:
            first = ("R", 1, 100, 111)
            record = {"cgroup":"0::/unit", "pid_ns":55}
            self.assertIsNone(pidfd_exit.open_bound(entry, first, record,
                lambda _: ("R", 1, 100, 112)))
            close.assert_called_once_with(17)
        with patch.object(pidfd_exit, "OPEN") as opened:
            self.assertIsNone(pidfd_exit.open_bound(Path("/tmp/100"), first, record,
                lambda _: first))
            opened.assert_not_called()

    def test_missing_rss_proof_is_not_read_failure_or_identity_change(self):
        with patch.object(pidfd_exit, "exited", return_value=True):
            self.assertTrue(pidfd_exit.prove(12, {"rss":None, "structural_unavailable":False, "stat_second_error":"FileNotFoundError"}))
            for change in ({"rss":1024}, {"stat_second_error":"identity_changed"},
                           {"structural_unavailable":True},{"status_error":"PermissionError"},
                           {"rss_reread":"identity_changed"},
                           {"missing_rss_stat":{"status":"identity_changed"}},
                           {"missing_rss_stat":{"status":"PermissionError"}}):
                self.assertFalse(pidfd_exit.prove(12, {"rss":None, "structural_unavailable":False, **change}))
            self.assertFalse(pidfd_exit.prove(None, {"rss":None,"structural_unavailable":False}))
        with patch.object(pidfd_exit, "exited", return_value=False):
            self.assertFalse(pidfd_exit.prove(12, {"rss":None,"structural_unavailable":False}))

    def test_tree_requires_exact_non_anchor_proof(self):
        a = record(100)
        b = record(101, rss=None, pidfd_exit_proven=True,
                   stat_second_error="FileNotFoundError")
        self.assertEqual(tree.rss_bytes({100:a, 101:b},{100,101},anchor_pid=100),1024)
        for change in ({"pidfd_exit_proven":False},{"cgroup":None},
                       {"stat_second_error":"identity_changed"},{"status_error":"PermissionError"},
                       {"structural_unavailable":True},{"pid":102},
                       {"rss_reread":"identity_changed"},
                       {"missing_rss_stat":{"status":"identity_changed"}},
                       {"missing_rss_stat":{"status":"PermissionError"}}):
            with self.assertRaises(GuardExceeded):
                tree.rss_bytes({100:a,101:{**b,**change}},{100,101},anchor_pid=100)
        with self.assertRaises(GuardExceeded):
            tree.rss_bytes({100:{**a,"rss":None,"pidfd_exit_proven":True}},{100},anchor_pid=100)
