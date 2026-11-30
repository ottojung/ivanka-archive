"""End-to-end regression for the 22:34:42Z COPY-only natural-exit race.

A fast helper can exit and be reaped before the independent observer re-locates
the bound leader, so ``startup.locate`` reports identity_lost. The observer must
not then write fail-closed evidence that rejects an otherwise successful
receipt: with a live, exact controller and a fresh exact-absence re-snapshot it
finalizes the group as a natural exit, and never signals a PID or queries free
space. Everything here is deterministic and uses a temp journal; no live PX,
STOP sentinel, lease, receipt or container is touched.
"""
import tempfile
import unittest
from pathlib import Path

from expanded import p1_bounded_pilot_runner as runner
from fail_closed_guard import heartbeat, lease, watchdog

IDENT = "copy-f4d74ecc586ae0df"  # exact worker from the rejected receipt
LEADER = 851069                  # bound pid == pgid, reaped before observer read
CONTROLLER = 4242                # live, identity-matching controller
GRAPHROOT = runner.SHARED_PX_BOUNDARY["graphroot"]


def rec(pid, ppid, rss, starttime, *, state="S", pgid=None, ns=7):
    return {"pid": pid, "ppid": ppid, "rss": rss, "starttime": starttime,
            "pid_ns": ns, "cmdline_sha": "ctrl", "cgroup": "0::/",
            "state": state, "exit_proven": state in ("Z", "X", "x"),
            "pgid": pgid if pgid is not None else pid,
            "structural_unavailable": False}


class ObserverNaturalExitIdentityRaceTest(unittest.TestCase):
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
        lease.acquire(self.root, IDENT, "copy_overlay", owner=IDENT)
        lease.bind_group(
            self.root, IDENT, LEADER, LEADER, [10, 7], owner=IDENT,
            helper=True, plan_sha256="a" * 64, graphroot=GRAPHROOT,
            storage_conf_sha256=runner.PINS_V2["storage_conf"],
            base_image=runner.PARENT_IMAGE, base_layers=[], baseline_ids=[])

    def beat(self):
        heartbeat.emit(
            self.root, IDENT, pid=CONTROLLER,
            table={CONTROLLER: rec(CONTROLLER, 1, 1000, 100)},
            monotonic=lambda: 0.0, wall=lambda: self.now,
            target=heartbeat.path(self.root, IDENT))

    def observe(self, stale, fresh):
        calls = []

        def snapshot():
            calls.append(len(calls))
            return stale if len(calls) == 1 else fresh

        namespace_cache = {"graphroot": GRAPHROOT, "verified_at": self.now}
        return watchdog.check_once(
            self.root, IDENT, storage_conf=self.conf, graphroot=GRAPHROOT,
            env=self.env, monotonic=lambda: 0.0, wall_clock=lambda: self.now,
            snapshot=snapshot, namespace_cache=namespace_cache,
            measure=lambda: (_ for _ in ()).throw(
                AssertionError("no free-space query is allowed")),
            stop=lambda pgid: (_ for _ in ()).throw(
                AssertionError("observer must never signal a PID")))

    def stale_leader_gone(self):
        # Controller live, one bound-PGID child zombie, bound leader reaped:
        # startup.locate delegates to identity_lost on this snapshot.
        return {CONTROLLER: rec(CONTROLLER, 1, 1000, 100),
                101: rec(101, LEADER, None, 11, state="Z", pgid=LEADER)}

    def fresh_absence(self):
        # The re-snapshot is a real /proc table: the controller is still live
        # and identity-matching, only the exact bound group is gone.
        return {CONTROLLER: rec(CONTROLLER, 1, 1000, 100)}

    def test_fast_helper_natural_exit_writes_no_fail_closed_evidence(self):
        self.bind()
        self.beat()
        observed = self.observe(self.stale_leader_gone(), self.fresh_absence())
        self.assertEqual(observed["result"], "observing")
        self.assertEqual(observed["lease_state"], "bound_group")
        self.assertEqual(watchdog.read_evidence(self.root), [])

    def test_successful_receipt_accepted_after_race(self):
        self.bind()
        self.beat()
        self.observe(self.stale_leader_gone(), self.fresh_absence())
        self.assertEqual(watchdog.read_evidence(self.root), [])
        teardown = {
            "method": "natural_exit_absence_proven", "stopped": True,
            "process_group": LEADER, "kernel_enforcement": False,
            "orphan_cleanup": {
                "method": "exact_full_id_base_proof", "graphroot": GRAPHROOT,
                "expected_base": runner.PARENT_IMAGE,
                "fresh_absence_check": True, "kernel_enforcement": False,
                "baseline_ids": []}}
        lease.release(self.root, IDENT, owner=IDENT, proof=teardown)
        bind = runner.verify_copy_overlay_lease(
            self.root, IDENT, plan_sha="a" * 64, base_layers=[],
            teardown=teardown, orphan_baseline_ids=[])
        self.assertEqual(bind["pid"], LEADER)

    def test_reused_leader_still_produces_fail_closed_evidence(self):
        self.bind()
        self.beat()
        reused = {CONTROLLER: rec(CONTROLLER, 1, 1000, 100),
                  LEADER: rec(LEADER, 1, None, 999, state="Z", pgid=LEADER),
                  101: rec(101, LEADER, None, 11, state="Z", pgid=LEADER)}
        with self.assertRaises(Exception):
            self.observe(self.stale_leader_gone(), reused)
        evidence = [event for event in watchdog.read_evidence(self.root)
                    if event.get("result") == "fail_closed"]
        self.assertTrue(evidence)
        self.assertEqual(evidence[-1]["reason"], "identity_lost")


if __name__ == "__main__":
    unittest.main()
