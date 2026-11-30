"""Build-mode finalization across transient measurement gaps.

Hermetic process tables plus one isolated non-worker child process lifecycle.
No live PX/P1 worker, STOP, lease, service, podman store, receipt or benchmark
is touched. A missing RSS value is never fabricated and never authorizes an
exit; only a real measured live group or exact absence/quiescence may decide.
"""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from expanded import p1_bounded_pilot_runner as runner
from fail_closed_guard import heartbeat, lease, proc, watchdog

IDENT = "measurement-finalization-2jv"
LEADER = 851069
CONTROLLER = 4242
GRAPHROOT = runner.SHARED_PX_BOUNDARY["graphroot"]


def rec(pid, ppid, rss, starttime, *, state="S", pgid=None, ns=7,
        cmd="ctrl", structural_unavailable=False):
    return {"pid": pid, "ppid": ppid, "rss": rss, "starttime": starttime,
            "pid_ns": ns, "cmdline_sha": cmd, "cgroup": "0::/",
            "state": state, "exit_proven": state in ("Z", "X", "x"),
            "pgid": pid if pgid is None else pgid,
            "structural_unavailable": structural_unavailable}


class MeasurementFinalizationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.conf = self.root / "storage.conf"
        self.conf.write_text(
            '[storage]\ndriver = "overlay"\ngraphroot = "%s"\nrunroot = "%s/run"\n'
            % (GRAPHROOT, GRAPHROOT))
        self.env = {"CONTAINERS_STORAGE_CONF": str(self.conf),
                    "CONTAINERS_CONF": "/host/other.conf"}
        self.now = 1000.0

    def bind(self, ident=IDENT, leader=LEADER, starttime=10, mode="build"):
        lease.acquire(self.root, ident, mode, owner=ident)
        lease.bind_group(self.root, ident, leader, leader,
                         [starttime, 7, "ctrl"], owner=ident, mode=mode,
                         graphroot=GRAPHROOT,
                         storage_conf_sha256=runner.PINS_V2["storage_conf"])

    def beat(self, ident=IDENT, controller=CONTROLLER, starttime=100):
        heartbeat.emit(
            self.root, ident, pid=controller,
            table={controller: rec(controller, 1, 1000, starttime)},
            monotonic=lambda: 0.0, wall=lambda: self.now,
            target=heartbeat.path(self.root, ident))

    def gap(self):
        # Leader is present but VmRSS is unreadable: genuine measurement gap.
        return {CONTROLLER: rec(CONTROLLER, 1, 1000, 100),
                LEADER: rec(LEADER, 1, None, 10, pgid=LEADER)}

    def absent(self):
        return {CONTROLLER: rec(CONTROLLER, 1, 1000, 100)}

    def observe(self, tables, ident=IDENT):
        calls = []

        def snapshot():
            idx = min(len(calls), len(tables) - 1)
            calls.append(idx)
            return tables[idx]

        return watchdog.check_once(
            self.root, ident, storage_conf=self.conf, graphroot=GRAPHROOT,
            env=self.env, monotonic=lambda: 0.0,
            wall_clock=lambda: self.now, snapshot=snapshot,
            namespace_cache={"graphroot": GRAPHROOT, "verified_at": self.now},
            measure=lambda: (_ for _ in ()).throw(
                AssertionError("no free-space query is allowed")),
            stop=lambda pgid: (_ for _ in ()).throw(
                AssertionError("observer must never signal a PID")))

    def test_measurement_gap_then_exit_then_absence_finalizes(self):
        self.bind(); self.beat()
        # Four measurement-gap snapshots outlast the three dedicated RSS
        # retries; only the new generic finalization transition can continue.
        tables = [self.gap() for _ in range(5)] + [self.absent()]
        observed = self.observe(tables)
        self.assertEqual(observed["result"], "observing")
        self.assertEqual(watchdog.read_evidence(self.root), [])

    def test_persistent_live_missing_rss_fails_closed(self):
        self.bind(); self.beat()
        with self.assertRaises(Exception):
            self.observe([self.gap() for _ in range(20)])
        evidence = [e for e in watchdog.read_evidence(self.root)
                    if e.get("result") == "fail_closed"]
        self.assertTrue(evidence)
        self.assertEqual(evidence[-1]["reason"], "measurement_unavailable")

    def test_controller_drift_and_pid_reuse_fail(self):
        cases = (
            ("controller_drift",
             {CONTROLLER: rec(CONTROLLER, 1, 1000, 999),
              LEADER: rec(LEADER, 1, None, 10, pgid=LEADER)},
             "measurement_unavailable"),
            ("pid_reuse",
             {CONTROLLER: rec(CONTROLLER, 1, 1000, 100),
              LEADER: rec(LEADER, 1, None, 77, pgid=LEADER)},
             "identity_lost"),
        )
        for name, fresh, reason in cases:
            with self.subTest(name=name):
                self.setUp()
                self.bind(); self.beat()
                tables = [self.gap(), fresh]
                with self.assertRaises(Exception):
                    self.observe(tables)
                evidence = [e for e in watchdog.read_evidence(self.root)
                            if e.get("result") == "fail_closed"]
                self.assertTrue(evidence)
                self.assertEqual(evidence[-1]["reason"], reason)

    def test_isolated_process_lifecycle_absence_is_real(self):
        ident = "isolated-lifecycle-nonworker"
        child = subprocess.Popen(["sleep", "0.4"], start_new_session=True)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        live = proc.snapshot()
        record = live.get(child.pid)
        self.assertIsNotNone(record)
        self.assertEqual(record.get("pgid"), child.pid)
        self.assertIsNotNone(record.get("starttime"))
        self.assertIsNotNone(record.get("pid_ns"))
        self.bind(ident=ident, leader=child.pid,
                  starttime=record["starttime"], mode="build")
        controller_pid = os.getpid()
        controller_record = proc.snapshot().get(controller_pid)
        self.assertIsNotNone(controller_record)
        heartbeat.emit(
            self.root, ident, pid=controller_pid,
            table={controller_pid: controller_record},
            monotonic=lambda: 0.0, wall=lambda: self.now,
            target=heartbeat.path(self.root, ident))
        child.wait(timeout=5)
        time.sleep(0.05)
        observed = watchdog.check_once(
            self.root, ident, storage_conf=self.conf, graphroot=GRAPHROOT,
            env=self.env, monotonic=lambda: 0.0,
            wall_clock=lambda: self.now, snapshot=proc.snapshot,
            namespace_cache={"graphroot": GRAPHROOT, "verified_at": self.now},
            measure=lambda: (_ for _ in ()).throw(
                AssertionError("no free-space query is allowed")),
            stop=lambda pgid: (_ for _ in ()).throw(
                AssertionError("observer must never signal a PID")))
        self.assertEqual(observed["result"], "observing")
        self.assertEqual(watchdog.read_evidence(self.root), [])


if __name__ == "__main__":
    unittest.main()
