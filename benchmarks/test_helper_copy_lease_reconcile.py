"""Startup reconciliation of stable two-field COPY helper bindings.

Hermetic tests only: no live journal, STOP, service, worker or receipt is read
or mutated. The helper contract is the durable bind emitted by copy_overlay:
mode=copy_overlay, helper=True, pid==pgid, plan_sha256 and graphroot present,
and fingerprint=(starttime, pid_ns) with no cmdline_sha. Absence must use the
same conservative proof as watchdog.group_absence_proven: no partial snapshot,
and neither the bound identity nor the bound PGID may remain.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fail_closed_guard import lease, proc


PLAN = "3d57a245a6a6cbe6" + "0" * 48
GRAPHROOT = "/workspace/ivanka-exploratory-podman-20261121/store"
IDENT = "copy-3d57a245a6a6cbe6"
PID = 616317
START = 477326749
NS = 4026532737


def rec(pid, *, start=START, ns=NS, pgid=None, state="R", rss=100,
        structural_unavailable=False, cmd="micall"):
    return {"pid": pid, "ppid": 1, "rss": rss, "pid_ns": ns,
            "starttime": start, "cmdline_sha": cmd, "cgroup": "0::/",
            "pgid": pid if pgid is None else pgid, "state": state,
            "structural_unavailable": structural_unavailable}


class StableCopyHelperReconcileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {}
        self.bind(helper=True, finger=[START, NS])

    def bind(self, *, helper, finger, plan=PLAN, graphroot=GRAPHROOT):
        lease.acquire(self.root, IDENT, "copy_overlay")
        lease.bind_group(self.root, IDENT, PID, PID, finger, owner=IDENT,
                         mode="copy_overlay", helper=helper,
                         plan_sha256=plan, graphroot=graphroot,
                         baseline_ids=[], base_image="sha256:" + "a" * 64)

    def reconcile(self, table):
        with patch.object(proc, "snapshot", return_value=table):
            return lease.reconcile(self.root, self.env)

    def test_absent_stable_helper_is_proven(self):
        report = self.reconcile({})
        self.assertEqual(report["blocked"], [])
        self.assertEqual(len(report["closed"]), 1)
        self.assertEqual(report["closed"][0]["reason"], "proven_absent")
        self.assertEqual(report["closed"][0]["contract"], "stable_helper_two_field")
        self.assertEqual(lease.latest(lease.events(self.root))[IDENT]["state"], "reconciled")

    def test_live_bound_helper_and_group_are_blocked(self):
        report = self.reconcile({PID: rec(PID)})
        self.assertEqual(report["closed"], [])
        self.assertEqual(report["blocked"][0]["reason"], "orphan_process_alive")
        report = self.reconcile({999: rec(999, start=1, pgid=PID)})
        self.assertEqual(report["blocked"][0]["reason"], "orphan_process_alive")
        self.assertEqual(report["blocked"][0]["detail"], "bound helper group member alive")

    def test_unknown_identity_reuse_and_ambiguous_identity_block(self):
        report = self.reconcile({PID: rec(PID, pgid=999)})
        self.assertEqual(report["blocked"][0]["reason"], "identity_lost")
        self.assertIn("another group", report["blocked"][0]["detail"])
        report = self.reconcile({PID: rec(PID), 999: rec(999, pgid=PID + 1)})
        self.assertEqual(report["blocked"][0]["reason"], "ambiguous_identity")

    def test_partial_snapshot_and_snapshot_failure_block(self):
        report = self.reconcile({999: rec(999, start=1, pgid=1,
                                          structural_unavailable=True)})
        self.assertEqual(report["blocked"][0]["reason"], "liveness_unknown")
        self.assertEqual(report["blocked"][0]["detail"], "partial snapshot")
        with patch.object(proc, "snapshot", side_effect=OSError("proc unavailable")):
            report = lease.reconcile(self.root, self.env)
        self.assertEqual(report["blocked"][0]["reason"], "liveness_unknown")

    def test_unrelated_pid_reuse_is_safe_absence(self):
        # The old bound PID may be reused by an unrelated task with a different
        # kernel identity and a different PGID: exact group absence is proven.
        report = self.reconcile({PID: rec(PID, start=START + 7, pgid=999)})
        self.assertEqual(report["blocked"], [])
        self.assertEqual(report["closed"][0]["reason"], "proven_absent")
        self.assertEqual(report["closed"][0]["contract"], "stable_helper_two_field")

    def test_two_field_without_helper_contract_stays_ambiguous(self):
        for helper, plan, graphroot in (
                (False, PLAN, GRAPHROOT),
                (True, "bad-plan", GRAPHROOT),
                (True, PLAN, "")):
            with self.subTest(helper=helper, plan=plan, graphroot=graphroot):
                lease.path(self.root).unlink()
                self.bind(helper=helper, finger=[START, NS], plan=plan,
                          graphroot=graphroot)
                report = self.reconcile({})
                self.assertEqual(report["blocked"][0]["reason"], "ambiguous_lease")

    def test_legacy_three_field_binding_unchanged(self):
        lease.path(self.root).unlink()
        self.bind(helper=False, finger=[START, NS, "cmd-sha"])
        report = self.reconcile({PID: rec(PID, cmd="cmd-sha")})
        self.assertEqual(report["blocked"][0]["reason"], "orphan_process_alive")
        report = self.reconcile({})
        self.assertEqual(report["closed"][0]["reason"], "proven_absent")
        self.assertNotIn("contract", report["closed"][0])

    def test_blocked_report_never_rewrites_ownership(self):
        report = self.reconcile({PID: rec(PID)})
        self.assertTrue(report["blocked"])
        active = lease.latest(lease.events(self.root))[IDENT]
        self.assertEqual(active["state"], "active")
        self.assertEqual(active["fingerprint"], [START, NS])
        self.assertTrue(active["helper"])


if __name__ == "__main__":
    unittest.main()
