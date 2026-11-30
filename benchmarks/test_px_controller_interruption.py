"""Controller-restart lease accounting for the PX single-worker runner.

A graceful SIGTERM/SIGINT (s6 restart or coordinator cutover) used to bypass
the local ``finally`` in launch.operate: the durable lease stayed active, no
terminal receipt was written, and the supervised cohort could not advance
until an operator reconciled the lease by hand. These hermetic tests pin the
new contract: an interruption is a genuine fail-closed failure with a receipt,
and a lease is closed only through the existing exact-absence guard protocol.
No live worker, podman store, journal, STOP or service is touched.
"""
import copy
import hashlib
import json
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assembler_bench.exploratory_policy import checked
from assembler_bench.exploratory_runtime import launch
from fail_closed_guard import heartbeat, lease

REG = Path(__file__).parent / "assembler_bench/exploratory_candidates.json"
PROOF = {"removed_external_build_containers": [["abcdef012345", "job-working-container"]]}


class ControllerInterruptionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = self.root / "store"
        self.store.mkdir()
        policy = copy.deepcopy(checked(REG))
        policy["policy"]["dedicated_podman_storage_conf"] = str(self.root / "storage.conf")
        policy["policy"]["dedicated_image_store_root"] = str(self.store)
        (self.root / "storage.conf").write_text(
            '[storage]\ndriver = "overlay"\ngraphroot = "' + str(self.store / "store") +
            '"\nrunroot = "' + str(self.store / "run") + '"\n')
        base = {"schema": "ivanka.exploratory.storage-baseline.v1",
                "root": str(self.root), "image_store": str(self.store),
                "workspace": str(self.root), "base_store_bytes": 0,
                "frozen_manifest_sha256":
                    policy["policy"]["frozen_seven_manifest_sha256"],
                "active_job": None}
        self.baseline = self.root / "baseline.json"
        self.baseline.write_text(json.dumps(base))
        policy["storage_baseline_sha256"] = hashlib.sha256(
            self.baseline.read_bytes()).hexdigest()
        patcher = patch("assembler_bench.exploratory_runtime.setup.checked",
                        return_value=policy)
        patcher.start()
        self.addCleanup(patcher.stop)
        heartbeat.ping(self.root)
        self.original_handlers = {sig: signal.getsignal(sig)
                                  for sig in (signal.SIGTERM, signal.SIGINT)}

    def interrupted_watch(self, signame="SIGTERM"):
        """Stand in for a graceful stop delivered during the guarded watch."""
        def watch(*args, **kwargs):
            for sig in (signal.SIGTERM, signal.SIGINT):
                self.assertIsNot(signal.getsignal(sig), signal.SIG_DFL,
                                 "controller signal handler was not installed")
            raise launch.ControllerInterrupted(signame)
        return watch

    def receipt(self):
        records = list(self.root.glob("run-*.json"))
        self.assertEqual(len(records), 1)
        return json.loads(records[0].read_text())

    def test_sigterm_writes_failure_receipt_and_closes_own_lease(self):
        with patch("assembler_bench.exploratory_runtime.launch.watch",
                   side_effect=self.interrupted_watch()), \
             patch("assembler_bench.exploratory_runtime.launch.clean_stopped_build",
                   return_value=PROOF):
            state = launch.operate(REG, self.baseline, "skesa", "build",
                                   [sys.executable, "-c", "import time; time.sleep(9)"],
                                   1024**3)
        receipt = self.receipt()
        self.assertEqual(receipt, state)
        self.assertEqual(state["status"], "killed")
        self.assertEqual(state["reason"], "controller_interrupted:SIGTERM")
        self.assertIn("interruption_reconcile", state)
        self.assertEqual(state["interruption_reconcile"]["blocked"], [])
        self.assertEqual(state["lease_state"], "reconciled_absent")
        self.assertEqual(state["lease_release_note"],
                         "already_closed_by_reconciliation")
        current = lease.latest(lease.events(self.root))
        ident = next(iter(current))
        self.assertEqual(current[ident]["state"], "reconciled")
        self.assertEqual(signal.getsignal(signal.SIGTERM),
                         self.original_handlers[signal.SIGTERM])

    def test_sigterm_reconciles_even_when_teardown_unverified(self):
        with patch("assembler_bench.exploratory_runtime.launch.watch",
                   side_effect=self.interrupted_watch("SIGINT")), \
             patch("assembler_bench.exploratory_runtime.launch.clean_stopped_build",
                   side_effect=OSError("store unavailable")):
            state = launch.operate(REG, self.baseline, "skesa", "build",
                                   [sys.executable, "-c", "import time; time.sleep(9)"],
                                   1024**3)
        self.assertEqual(state["status"], "killed")
        self.assertEqual(state["reason"], "controller_interrupted:SIGINT")
        self.assertEqual(state["lease_state"], "reconciled_absent")
        self.assertIn("orphan_cleanup_error", state)
        current = lease.latest(lease.events(self.root))
        self.assertEqual(next(iter(current.values()))["state"], "reconciled")
        self.assertEqual(signal.getsignal(signal.SIGINT),
                         self.original_handlers[signal.SIGINT])

    def test_blocked_reconcile_never_clears_someone_elses_lease(self):
        real_reconcile = lease.reconcile
        calls = []

        def reconcile_then_block(root, env, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                return real_reconcile(root, env, **kwargs)  # admission
            return {"schema": lease.REPORT_SCHEMA, "blocked": [
                        {"lease": "foreign-1", "reason": "orphan_container_alive"}],
                    "closed": [], "watchdog_required": False}

        with patch("assembler_bench.exploratory_runtime.launch.watch",
                   side_effect=self.interrupted_watch()), \
             patch("assembler_bench.exploratory_runtime.launch.clean_stopped_build",
                   return_value=PROOF), \
             patch("fail_closed_guard.lease.reconcile", side_effect=reconcile_then_block):
            state = launch.operate(REG, self.baseline, "skesa", "build",
                                   [sys.executable, "-c", "import time; time.sleep(9)"],
                                   1024**3)
        self.assertEqual(len(calls), 2)
        self.assertEqual(state["status"], "killed")
        self.assertTrue(state["interruption_reconcile"]["blocked"])
        current = lease.latest(lease.events(self.root))
        self.assertEqual(next(iter(current.values()))["state"], "released")
        self.assertNotIn("reconciled", [event.get("state")
                                        for event in lease.events(self.root)])

    def test_no_success_claim_on_interruption(self):
        with patch("assembler_bench.exploratory_runtime.launch.watch",
                   side_effect=self.interrupted_watch()), \
             patch("assembler_bench.exploratory_runtime.launch.clean_stopped_build",
                   return_value=PROOF):
            state = launch.operate(REG, self.baseline, "skesa", "build",
                                   [sys.executable, "-c", "import time; time.sleep(9)"],
                                   1024**3)
        self.assertNotEqual(state["status"], "finished")
        self.assertIsNone(state["peak_rss"])
        self.assertNotIn("output_path", state)
        self.assertNotIn("seconds", state)


if __name__ == "__main__":
    unittest.main()
