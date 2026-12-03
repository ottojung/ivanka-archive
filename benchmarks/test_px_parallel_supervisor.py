"""Hermetic integration of the actual concurrent PX coordinator."""
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from assembler_bench import px_parallel_supervisor as parallel
from assembler_bench import px_cohort_scheduler as sched
from fail_closed_guard.resource_budget import Budget, GIB
from fail_closed_guard import resource_pool


class SupervisorTests(unittest.TestCase):
    def test_dispatch_concurrent_drain_and_checkpoint(self):
        self._check_drain(False)

    def test_existing_boundary_drains_and_checkpoints(self):
        self._check_drain(True)

    def _check_drain(self, claim):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            budget = Budget(30, 30*GIB, 5*GIB, 2, 10, 4_000_000_000)
            resource_pool.initialize(root, budget)
            arms = [{"tool_id": "opaque", "alias": f"PX-R{i:03d}",
                     "cohort": "physical"} for i in range(1, 6)]
            plan = {"tools": ["opaque"], "expected_counts": {"physical": 5, "synthetic": 5},
                    "remap_all_ids": []}
            supervisor = MagicMock()
            supervisor.root = root
            supervisor.registry = root / "registry.json"
            supervisor.remap_runner = None
            supervisor._stopped.return_value = False
            entered = threading.Barrier(3, timeout=3)
            calls = []
            archived = []
            lock = threading.Lock()

            def run(arm, _plan, completed, **kwargs):
                with lock:
                    calls.append(arm["alias"])
                    n = len(calls)
                self.assertEqual(kwargs["parallel_request"].profile.threads, 10)
                if n <= 3:
                    entered.wait()
                    if claim:
                        (root / "P1_BOUNDARY_CLAIM").touch()
                    else:
                        supervisor._stopped.return_value = True
                completed.append(sched.receipt_id(arm))

            supervisor._run_arm.side_effect = run

            def maintain(base, arm):
                import hashlib
                from fail_closed_guard.errors import GuardExceeded
                key = parallel.request_key(arm)
                arm_lock = base / "state" / "parallel-arm-locks" / (
                    hashlib.sha256(key.encode()).hexdigest() + ".lock")
                with self.assertRaises(GuardExceeded):
                    with resource_pool.locked(arm_lock, blocking=False):
                        self.fail("arm lock released prematurely")
                with self.assertRaises(GuardExceeded):
                    with resource_pool.locked(base / ".global-worker.lock", blocking=False):
                        self.fail("shared barrier released prematurely")
                archived.append(arm["alias"])

            from assembler_bench import px_failure_diagnostic_archive
            with patch.object(px_failure_diagnostic_archive, "after_parallel_terminal",
                              side_effect=maintain), \
                 patch.object(parallel.sup.terminal_recovery, "consume_records"), \
                 patch.object(parallel.sup, "eligibility_fingerprint", return_value="pin"), \
                 patch.object(sched, "build_plan", return_value=plan), \
                 patch.object(sched, "resume", return_value=arms), \
                 patch.object(sched, "verify_receipt", return_value=None), \
                 patch.object(parallel.sup, "verify_handoff", return_value=True), \
                 patch.object(sched, "write_checkpoint") as checkpoint:
                result = parallel.start_parallel(supervisor)
            self.assertEqual(result["status"], "stopped")
            self.assertEqual(len(calls), 3)
            self.assertEqual(len(set(calls)), 3)
            self.assertEqual(archived, [])  # No automatic archive after terminal execution.
            self.assertEqual(len(result["completed"]), 3)
            self.assertEqual(result["remaining"], 2)
            self.assertEqual(len(checkpoint.call_args.args[2]), 3)

    def test_all_deferred_does_not_spin_or_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            resource_pool.initialize(root, Budget(30, 30*GIB, 5*GIB, 2, 10, 4_000_000_000))
            arm = {"tool_id": "opaque", "alias": "PX-R001", "cohort": "physical"}
            supervisor = MagicMock()
            supervisor.root = root
            supervisor.registry = root / "registry.json"
            supervisor.remap_runner = None
            supervisor._stopped.return_value = False
            supervisor._run_arm.return_value = "deferred"
            plan = {"tools": ["opaque"], "expected_counts": {"physical": 1, "synthetic": 1}}
            with patch.object(parallel.sup.terminal_recovery, "consume_records"), \
                 patch.object(parallel.sup, "eligibility_fingerprint", return_value="pin"), \
                 patch.object(sched, "build_plan", return_value=plan), \
                 patch.object(sched, "resume", return_value=[arm]), \
                 patch.object(sched, "verify_receipt", return_value=None), \
                 patch.object(parallel.sup, "verify_handoff", return_value=True), \
                 patch.object(sched, "write_checkpoint") as checkpoint:
                result = parallel.start_parallel(supervisor)
            self.assertEqual(result["status"], "deferred")
            self.assertEqual(result["remaining"], 1)
            self.assertEqual(result["completed"], [])
            self.assertEqual(supervisor._run_arm.call_count, 1)
            checkpoint.assert_not_called()

    def test_existing_boundary_refuses_new_work_before_plan_or_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            resource_pool.initialize(root, Budget(30, 30*GIB, 5*GIB, 2, 10, 4_000_000_000))
            (root / "P1_BOUNDARY_CLAIM").touch()
            supervisor = MagicMock()
            supervisor.root = root
            supervisor._stopped.return_value = False
            with patch.object(sched, "build_plan") as plan:
                result = parallel.start_parallel(supervisor)
            self.assertEqual(result["status"], "stopped")
            plan.assert_not_called()
            with patch.object(sched, "verify_receipt") as verify:
                with self.assertRaises(parallel.Deferred):
                    parallel.execute_arm(supervisor, {}, {}, None, "pin")
                verify.assert_not_called()
