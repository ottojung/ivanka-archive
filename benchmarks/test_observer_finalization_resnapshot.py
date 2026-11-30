"""Bounded observer finalization re-read for the build teardown window.

A build-mode leader can be reaped while its controller is still finishing
teardown. The observer's first finalization snapshot may then see the exact
group still live (identity_lost) even though the build completed. A bounded
re-read inside the same wall budget, re-verifying the same live controller on
every fresh table, accepts that transient window. Persistent ambiguity, a
drifted controller, expired budget and a still-live group still fail closed.
No PID is signalled and no free-space query is made.
"""
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from expanded import p1_bounded_pilot_runner as runner
from fail_closed_guard import heartbeat, lease, watchdog

IDENT = "savage-finalization-2jv"
LEADER = 851069
CONTROLLER = 4242
GRAPHROOT = runner.SHARED_PX_BOUNDARY["graphroot"]


def rec(pid, ppid, rss, starttime, *, state="S", pgid=None, ns=7):
    return {"pid": pid, "ppid": ppid, "rss": rss, "starttime": starttime,
            "pid_ns": ns, "cmdline_sha": "ctrl", "cgroup": "0::/",
            "state": state, "exit_proven": state in ("Z", "X", "x"),
            "pgid": pgid if pgid is not None else pid,
            "structural_unavailable": False}


class FinalizationResnapshotTest(unittest.TestCase):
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

    def bind(self):
        lease.acquire(self.root, IDENT, "build", owner=IDENT)
        # Bound leader starttime 10; group member starttime 11 below, so a
        # snapshot with only that member is a genuine identity_lost for the
        # bound leader while the exact group is still live.
        lease.bind_group(self.root, IDENT, LEADER, LEADER, [10, 7, "ctrl"],
                         owner=IDENT, mode="build", graphroot=GRAPHROOT,
                         storage_conf_sha256=runner.PINS_V2["storage_conf"])

    def beat(self):
        heartbeat.emit(
            self.root, IDENT, pid=CONTROLLER,
            table={CONTROLLER: rec(CONTROLLER, 1, 1000, 100)},
            monotonic=lambda: 0.0, wall=lambda: self.now,
            target=heartbeat.path(self.root, IDENT))

    def stale(self):
        # Leader reaped; one bound-PGID child still live in this snapshot.
        return {CONTROLLER: rec(CONTROLLER, 1, 1000, 100),
                101: rec(101, LEADER, 2048, 11, state="R", pgid=LEADER)}

    def teardown_window(self):
        # The controller is still tearing the group down: a bound-PGID member
        # remains live, so exact absence/quiescence cannot be proved yet.
        return {CONTROLLER: rec(CONTROLLER, 1, 1000, 100),
                101: rec(101, LEADER, 2048, 11, state="R", pgid=LEADER)}

    def absent(self):
        return {CONTROLLER: rec(CONTROLLER, 1, 1000, 100)}

    def observe(self, tables, *, wall=None):
        calls = []

        def snapshot():
            idx = min(len(calls), len(tables) - 1)
            calls.append(idx)
            return tables[idx]

        return watchdog.check_once(
            self.root, IDENT, storage_conf=self.conf, graphroot=GRAPHROOT,
            env=self.env, monotonic=lambda: 0.0,
            wall_clock=wall or (lambda: self.now),
            snapshot=snapshot,
            namespace_cache={"graphroot": GRAPHROOT, "verified_at": self.now},
            measure=lambda: (_ for _ in ()).throw(
                AssertionError("no free-space query is allowed")),
            stop=lambda pgid: (_ for _ in ()).throw(
                AssertionError("observer must never signal a PID")))

    def test_transient_teardown_window_is_resampled(self):
        self.bind(); self.beat()
        observed = self.observe([self.stale(), self.teardown_window(),
                                 self.absent()])
        self.assertEqual(observed["result"], "observing")
        self.assertEqual(watchdog.read_evidence(self.root), [])

    def test_persistent_ambiguity_fails_closed(self):
        self.bind(); self.beat()
        with self.assertRaises(Exception):
            self.observe([self.stale(), self.teardown_window()])
        evidence = [e for e in watchdog.read_evidence(self.root)
                    if e.get("result") == "fail_closed"]
        self.assertTrue(evidence)
        self.assertEqual(evidence[-1]["reason"], "identity_lost")

    def test_controller_drift_on_finalization_reread_fails_closed(self):
        self.bind(); self.beat()
        drifted = {CONTROLLER: rec(CONTROLLER, 1, 1000, 999),
                   101: rec(101, LEADER, 2048, 11, state="R", pgid=LEADER)}
        with self.assertRaises(Exception):
            self.observe([self.stale(), self.teardown_window(), drifted])
        evidence = [e for e in watchdog.read_evidence(self.root)
                    if e.get("result") == "fail_closed"]
        self.assertTrue(evidence)

    def test_finalization_reread_is_bounded(self):
        self.bind(); self.beat()
        constant = self.teardown_window()
        with unittest.mock.patch.object(watchdog.time, "sleep") as sleep:
            with self.assertRaises(Exception):
                self.observe([self.stale(), constant])
        self.assertLessEqual(sleep.call_count,
                             watchdog.NATURAL_EXIT_OBSERVER_RESNAPSHOT_LIMIT)


if __name__ == "__main__":
    unittest.main()
