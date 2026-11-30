"""Privacy-safe diagnostics for build-only measurement failures.

These tests prove that fail-closed decisions are unchanged while a failed RSS
sample carries exact structural flags: root vs member, PID/PGID, starttime,
state, exit proof, and first/second stat error classes. No command line, path
or RSS value is added. A real higher-churn process-group fixture exercises both
the controller sampler and an independent observer with real /proc snapshots.
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fail_closed_guard import binding, build, heartbeat, lease, proc, tree, watchdog
from fail_closed_guard.errors import GuardExceeded

DIGEST = "a" * 64
FORBIDDEN_KEYS = ("cmdline_sha_value", "path", "argv", "command",
                  "rss_bytes", "vmrss")


def rec(pid, ppid=1, rss=1000, state="S", starttime=10, pid_ns=1,
        exit_proven=False, pgid=1, structural_unavailable=False,
        stat_first_error=None, stat_second_error=None, status_error=None):
    return {"pid": pid, "ppid": ppid, "pgid": pgid, "starttime": starttime,
            "pid_ns": pid_ns, "cmdline_sha": "c", "state": state,
            "exit_proven": exit_proven, "rss": rss, "cgroup": "0::/",
            "structural_unavailable": structural_unavailable,
            "stat_first_error": stat_first_error,
            "stat_second_error": stat_second_error,
            "status_error": status_error}


class ProcErrorClassTest(unittest.TestCase):
    def test_first_and_second_stat_errors_recorded_by_class_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "101"
            entry.mkdir()
            (entry / "stat").write_text("101 (x) R 1 1 0\n")
            (entry / "ns").mkdir()
            (entry / "ns" / "pid").write_text("")
            (entry / "cmdline").write_bytes(b"secret-path\0")
            (entry / "cgroup").write_text("0::/\n")
            with patch.object(proc, "_stat", side_effect=[
                    ("R", 1, 77, 900), PermissionError(13, "/secret")]):
                record = proc._record(entry)
        self.assertEqual(record["stat_second_error"], "PermissionError")
        self.assertFalse(record["exit_proven"])
        self.assertNotIn("/secret", repr(record))
        self.assertNotIn("secret-path", repr(record))

    def test_status_error_recorded_by_class_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "101"
            entry.mkdir()
            (entry / "stat").write_text("101 (x) R 1 1 0\n")
            (entry / "ns").mkdir()
            (entry / "ns" / "pid").write_text("")
            (entry / "cmdline").write_bytes(b"secret\0")
            (entry / "cgroup").write_text("0::/\n")
            real_read = Path.read_text
            def fail_status(path, *args, **kwargs):
                if path.name == "status":
                    raise PermissionError(13, "/proc/101/status")
                return real_read(path, *args, **kwargs)
            with patch.object(Path, "read_text", fail_status):
                record = proc._record(entry)
        self.assertEqual(record["status_error"], "PermissionError")
        self.assertIsNone(record["rss"])
        self.assertNotIn("/proc", repr(record))


class DiagnosticShapeTest(unittest.TestCase):
    def assert_private(self, detail):
        text = repr(detail)
        for key in FORBIDDEN_KEYS:
            self.assertNotIn(key, text)

    def test_root_failure_carries_root_scope_and_structural_flags(self):
        table = {100: rec(100, rss=None, state="S", status_error="OSError")}
        with patch.object(build.identity, "locate", return_value=100):
            with self.assertRaises(GuardExceeded) as caught:
                build.rss(table, {"fingerprint": (10, 1, "c"), "pid": 100})
        detail = caught.exception.measurement_detail
        self.assertEqual(detail["scope"], "root")
        self.assertEqual(detail["pid"], 100)
        self.assertEqual(detail["status_error"], "OSError")
        self.assertFalse(detail["rss_present"])
        self.assert_private(detail)

    def test_member_failure_carries_member_scope_and_error_classes(self):
        table = {100: rec(100, rss=2000, pgid=100),
                 101: rec(101, ppid=100, rss=None, pgid=100, state="R",
                          stat_second_error="FileNotFoundError")}
        with patch.object(build.identity, "locate", return_value=100):
            with self.assertRaises(GuardExceeded) as caught:
                build.rss(table, {"fingerprint": (10, 1, "c"), "pid": 100})
        detail = caught.exception.measurement_detail
        self.assertEqual(detail["scope"], "member")
        self.assertEqual(detail["pid"], 101)
        self.assertEqual(detail["stat_second_error"], "FileNotFoundError")
        self.assertEqual(detail["state"], "R")
        self.assertFalse(detail["exit_proven"])
        self.assert_private(detail)

    def test_live_unreadable_and_pilot_sample_still_fail_closed(self):
        live = rec(101, ppid=100, rss=None, pgid=100, state="R")
        table = {100: rec(100, rss=2000, pgid=100), 101: live}
        with self.assertRaises(GuardExceeded) as caught:
            tree.rss_bytes(table, {100, 101}, allow_exited=True)
        self.assertEqual(caught.exception.reason, "measurement_unavailable")
        exited = rec(101, ppid=100, rss=None, pgid=100, state="Z",
                     exit_proven=True, starttime=10)
        table[101] = exited
        with self.assertRaises(GuardExceeded) as caught:
            tree.rss_bytes(table, {100, 101})
        self.assertEqual(caught.exception.reason, "measurement_unavailable")


class RealChurnObserverTest(unittest.TestCase):
    def test_high_churn_group_controller_and_observer_stay_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graphroot = str(root / "store")
            conf = root / "storage.conf"
            conf.write_text(
                '[storage]\ndriver = "overlay"\ngraphroot = "%s"\nrunroot = "%s/run"\n'
                % (graphroot, graphroot))
            env = {"CONTAINERS_STORAGE_CONF": str(conf)}
            code = (
                "import os,time\n"
                "end=time.monotonic()+4.0\n"
                "while time.monotonic()<end:\n"
                "  kids=[]\n"
                "  for _ in range(12):\n"
                "    pid=os.fork()\n"
                "    if pid==0:\n"
                "      x=bytearray(256*1024)\n"
                "      os._exit(0)\n"
                "    kids.append(pid)\n"
                "  for pid in kids:\n"
                "    try: os.waitpid(pid,0)\n"
                "    except ChildProcessError: pass\n"
            )
            handle = subprocess.Popen(
                [sys.executable, "-c", code], stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True)
            binding_row = None
            try:
                for _ in range(100):
                    table = proc.snapshot()
                    row = table.get(handle.pid)
                    if row and all(row.get(k) is not None for k in
                                   ("starttime", "pid_ns", "cmdline_sha")):
                        binding_row = build.bind_launcher(handle.pid,
                                                          snapshot=table)
                        break
                    time.sleep(0.01)
                self.assertIsNotNone(binding_row)
                lease.acquire(root, "builder", "build", group_bound=True)
                lease.bind_group(root, "builder", handle.pid, handle.pid,
                                 binding_row["fingerprint"], mode="build",
                                 graphroot=graphroot,
                                 storage_conf_sha256=DIGEST)
                heartbeat.emit(root, "builder", pid=os.getpid(),
                               table=proc.snapshot())
                namespace = patch.object(
                    binding, "command",
                    side_effect=lambda argv, env, timeout=15: (
                        graphroot if argv[1] == "info" else ""))
                namespace.start()
                try:
                    samples = 0
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline and handle.poll() is None:
                        table = proc.snapshot()
                        if handle.poll() is not None:
                            break
                        try:
                            sampled = build.rss(table, binding_row)
                        except GuardExceeded as exc:
                            if handle.poll() is None:
                                raise
                            break
                        self.assertIsInstance(sampled, int)
                        observed = watchdog.check_once(
                            root, "builder", storage_conf=conf,
                            graphroot=graphroot, env=env,
                            heartbeat_path=heartbeat.path(root, "builder"),
                            snapshot=lambda table=table: table,
                            namespace_cache={},
                            measure=lambda: (_ for _ in ()).throw(
                                AssertionError("capacity query")),
                            stop=lambda pgid: (_ for _ in ()).throw(
                                AssertionError("healthy group stopped")))
                        self.assertEqual(observed["result"], "observing")
                        samples += 1
                    self.assertGreater(samples, 20)
                    self.assertEqual(watchdog.read_evidence(root), [])
                finally:
                    namespace.stop()
            finally:
                try:
                    build.stop_group(binding_row or {"pgid": handle.pid}, handle)
                except Exception:
                    if handle.poll() is None:
                        handle.kill()
                        handle.wait()
                if binding_row is not None:
                    lease.release(root, "builder",
                                  proof={"method": "real_churn_diagnostics"})


if __name__ == "__main__":
    unittest.main()
