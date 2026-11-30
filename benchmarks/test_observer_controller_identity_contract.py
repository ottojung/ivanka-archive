"""Observer/controller identity-vs-absence contract on the deployed source.

Pins the exact contract behind a fresh build-group finalization receipt:
observe_controller accepts a matching stable identity with a proven Z/X exit
and null RSS as an observation, but only a genuinely live controller may
witness finalization; a missing, exited, reused or unrelated same-tick record
fails closed. Everything here is hermetic: synthetic /proc tables and a temp
journal, with no live worker, lease, STOP, receipt or container touched.
"""
import tempfile
import unittest
from pathlib import Path

from expanded import p1_bounded_pilot_runner as runner
from fail_closed_guard import heartbeat, lease, watchdog
from fail_closed_guard.errors import GuardExceeded

IDENT = "copy-identity-contract-fixture"
LEADER = 851069
CONTROLLER = 4242
GRAPHROOT = runner.SHARED_PX_BOUNDARY["graphroot"]


def rec(pid, ppid, rss, starttime, *, state="S", pgid=None, ns=7,
        cmd="ctrl"):
    return {"pid": pid, "ppid": ppid, "rss": rss, "starttime": starttime,
            "pid_ns": ns, "cmdline_sha": cmd, "cgroup": "0::/",
            "state": state, "exit_proven": state in ("Z", "X", "x"),
            "pgid": pgid if pgid is not None else pid,
            "structural_unavailable": False}


def beat():
    return {"pid": CONTROLLER, "fingerprint": [100, 7],
            "cmdline_sha": "ctrl"}


def live_controller():
    return rec(CONTROLLER, 1, 1000, 100)


class ObserveControllerContractTest(unittest.TestCase):
    """An exit is observable, but never a live-controller witness."""

    def test_zombie_with_matching_identity_null_rss_is_accepted(self):
        table = {CONTROLLER: rec(CONTROLLER, 1, None, 100, state="Z")}
        observed = watchdog.observe_controller(beat(), table)
        self.assertEqual(observed["pid"], CONTROLLER)
        self.assertTrue(observed["identity"]["observed"]["identity_matches"])
        self.assertFalse(watchdog.controller_present(beat(), table))

    def test_dead_state_with_matching_identity_null_rss_is_accepted(self):
        table = {CONTROLLER: rec(CONTROLLER, 1, None, 100, state="X")}
        self.assertEqual(watchdog.observe_controller(beat(), table)["pid"],
                         CONTROLLER)
        self.assertFalse(watchdog.controller_present(beat(), table))

    def test_live_matching_controller_is_present(self):
        table = {CONTROLLER: live_controller()}
        self.assertEqual(watchdog.observe_controller(beat(), table)["pid"],
                         CONTROLLER)
        self.assertTrue(watchdog.controller_present(beat(), table))

    def test_reused_identity_fails_closed(self):
        table = {CONTROLLER: rec(CONTROLLER, 1, 1000, 999)}
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.observe_controller(beat(), table)
        self.assertEqual(caught.exception.reason, "identity_lost")
        self.assertFalse(watchdog.controller_present(beat(), table))

    def test_unrelated_same_tick_record_fails_closed(self):
        # A legacy three-part fingerprint locates by tick; a foreign PID on
        # that tick must never satisfy live-controller proof.
        legacy = {"pid": CONTROLLER,
                  "fingerprint": [100, 7, "ctrl"], "cmdline_sha": "ctrl"}
        table = {999: rec(999, 1, 1000, 100, pgid=999)}
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.observe_controller(legacy, table)
        self.assertEqual(caught.exception.reason, "identity_lost")
        self.assertFalse(watchdog.controller_present(legacy, table))

    def test_missing_controller_fails_closed(self):
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.observe_controller(beat(), {})
        self.assertEqual(caught.exception.reason, "identity_lost")


class FreshFinalizationContractTest(unittest.TestCase):
    """The narrow fresh path re-proves the controller before accepting absence."""

    def bound(self):
        return {"state": "bound_group", "pid": LEADER, "pgid": LEADER,
                "fingerprint": [10, 7], "stable": True,
                "mode": "copy_overlay"}

    def stale(self):
        return {}

    def finalize(self, fresh):
        return watchdog.verify_bound(
            self.bound(), {}, self.stale(), controller_live=True,
            heartbeat_record=beat(), resnapshot=lambda: fresh,
            controller_check=lambda table: watchdog.controller_present(
                beat(), table))

    def test_live_controller_proves_group_absence(self):
        observed = self.finalize({CONTROLLER: live_controller()})
        self.assertEqual(observed["state"], "natural_exit")
        self.assertIsNone(observed["rss"])
        self.assertEqual(observed["absence_proof"]["method"],
                         "process_group_absence_proven")

    def test_exited_controller_on_proof_snapshot_fails_closed(self):
        fresh = {CONTROLLER: rec(CONTROLLER, 1, None, 100, state="Z")}
        with self.assertRaises(GuardExceeded) as caught:
            self.finalize(fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")

    def test_reused_controller_on_proof_snapshot_fails_closed(self):
        fresh = {CONTROLLER: rec(CONTROLLER, 1, 1000, 999)}
        with self.assertRaises(GuardExceeded) as caught:
            self.finalize(fresh)
        self.assertEqual(caught.exception.reason, "identity_lost")


class FreshReceiptContractTest(unittest.TestCase):
    """A fresh receipt verifies; prior fail-closed evidence never becomes proof."""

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

    def observe(self, stale, fresh):
        calls = []

        def snapshot():
            calls.append(len(calls))
            return stale if len(calls) == 1 else fresh

        return watchdog.check_once(
            self.root, IDENT, storage_conf=self.conf, graphroot=GRAPHROOT,
            env=self.env, monotonic=lambda: 0.0, wall_clock=lambda: self.now,
            snapshot=snapshot, namespace_cache={"graphroot": GRAPHROOT,
                                                "verified_at": self.now},
            measure=lambda: (_ for _ in ()).throw(
                AssertionError("no free-space query is allowed")),
            stop=lambda pgid: (_ for _ in ()).throw(
                AssertionError("observer must never signal a PID")))

    def bind_and_beat(self):
        lease.acquire(self.root, IDENT, "copy_overlay", owner=IDENT)
        lease.bind_group(
            self.root, IDENT, LEADER, LEADER, [10, 7], owner=IDENT,
            helper=True, plan_sha256="a" * 64, graphroot=GRAPHROOT,
            storage_conf_sha256=runner.PINS_V2["storage_conf"],
            base_image=runner.PARENT_IMAGE, base_layers=[], baseline_ids=[])
        heartbeat.emit(
            self.root, IDENT, pid=CONTROLLER,
            table={CONTROLLER: live_controller()},
            monotonic=lambda: 0.0, wall=lambda: self.now,
            target=heartbeat.path(self.root, IDENT))

    def stale_leader_gone(self):
        return {CONTROLLER: live_controller(),
                101: rec(101, LEADER, None, 11, state="Z", pgid=LEADER)}

    def teardown_proof(self):
        return {
            "method": "natural_exit_absence_proven", "stopped": True,
            "process_group": LEADER, "kernel_enforcement": False,
            "orphan_cleanup": {
                "method": "exact_full_id_base_proof", "graphroot": GRAPHROOT,
                "expected_base": runner.PARENT_IMAGE,
                "fresh_absence_check": True, "kernel_enforcement": False,
                "baseline_ids": []}}

    def verify(self, proof):
        return runner.verify_copy_overlay_lease(
            self.root, IDENT, plan_sha="a" * 64, base_layers=[],
            teardown=proof, orphan_baseline_ids=[])

    def test_fresh_receipt_verifies_with_live_controller(self):
        self.bind_and_beat()
        observed = self.observe(self.stale_leader_gone(),
                                {CONTROLLER: live_controller()})
        self.assertEqual(observed["result"], "observing")
        self.assertEqual(watchdog.read_evidence(self.root), [])
        proof = self.teardown_proof()
        lease.release(self.root, IDENT, owner=IDENT, proof=proof)
        self.assertEqual(self.verify(proof)["pid"], LEADER)

    def test_exited_controller_blocks_receipt(self):
        self.bind_and_beat()
        stale = {CONTROLLER: rec(CONTROLLER, 1, None, 100, state="Z"),
                 101: rec(101, LEADER, None, 11, state="Z", pgid=LEADER)}
        with self.assertRaises(GuardExceeded):
            self.observe(stale, {CONTROLLER: live_controller()})
        evidence = [event for event in watchdog.read_evidence(self.root)
                    if event.get("result") == "fail_closed"]
        self.assertTrue(evidence)
        self.assertEqual(evidence[-1]["reason"], "identity_lost")
        proof = self.teardown_proof()
        lease.release(self.root, IDENT, owner=IDENT, proof=proof)
        with self.assertRaises(ValueError):
            self.verify(proof)

    def test_old_fail_closed_evidence_is_never_new_proof(self):
        self.bind_and_beat()
        self.observe(self.stale_leader_gone(),
                     {CONTROLLER: live_controller()})
        proof = self.teardown_proof()
        lease.release(self.root, IDENT, owner=IDENT, proof=proof)
        self.verify(proof)
        watchdog.append_evidence(self.root, {
            "schema": watchdog.SCHEMA, "worker": IDENT,
            "result": "fail_closed", "reason": "identity_lost",
            "action": "none", "cid": None, "teardown": None})
        with self.assertRaises(ValueError):
            self.verify(proof)


if __name__ == "__main__":
    unittest.main()
