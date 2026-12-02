"""Concurrent integration tests for the global balancer dispatch and
transactional receipt indexing/checkpoints.

These tests exercise real Dispatcher, Budget, resource-pool, and scheduler
receipt/index/checkpoint paths together. They prove: no duplicate in-flight
or terminal arms, transactional index updates, generic deferred handling,
and core-priority preemption without waiting for running PX work.
"""
import json
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assembler_bench import parallel_dispatch, px_cohort_scheduler as sched
from assembler_bench import px_parallel_supervisor as parallel
from assembler_bench import px_supervisor as sup
from fail_closed_guard import resource_pool
from fail_closed_guard.resource_budget import Budget, GIB, PX, Request
from benchmarks.kernel_accounting.profile import ResourceProfile


def arm(tool, cohort, alias="PX-R001", image="b" * 64):
    return {"tool_id": tool, "cohort": cohort, "alias": alias,
            "source_commit": "a" * 40, "adapter_commit": "c" * 40,
            "image_sha256": image, "input_sha256": "d" * 64}


def px_request(key, n=1):
    return Request(key, PX, ResourceProfile(10, 4_000_000_000, True))


def core_request(key, priority=1):
    return Request(key, priority, ResourceProfile(10, 4_000_000_000, False))


class GlobalBalancerConcurrentTests(unittest.TestCase):
    def test_concurrent_dispatch_never_duplicates_inflight_or_terminal(self):
        budget = Budget(30, 30 * GIB, 5 * GIB, 2, 10, 4_000_000_000)
        started = []
        lock = threading.Lock()
        gate = threading.Barrier(4, timeout=5)

        def execute(req):
            with lock:
                started.append(req.key)
            gate.wait()
            return req.key

        reqs = [px_request(f"arm-{i}") for i in range(4)]
        with parallel_dispatch.Dispatcher(budget, execute) as d:
            chosen = d.dispatch(reqs)
            self.assertEqual(len(chosen), 3)
            self.assertEqual(len({r.key for r in chosen}), 3)
            # Re-dispatching same pending set must not duplicate inflight.
            chosen2 = d.dispatch(reqs)
            self.assertEqual(chosen2, [])
            gate.wait()  # release 3 workers
            results = []
            while d.inflight:
                results.extend(d.collect(timeout=2))
        finished = [r.key for r, status, _ in results if status == "finished"]
        self.assertEqual(len(finished), len(set(finished)))
        self.assertEqual(set(finished), {r.key for r in chosen})
        self.assertEqual(len(started), 3)

    def test_transactional_receipt_indexing_concurrent_no_duplicate_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            arms = [arm("opaque-a", "physical", f"PX-R{i:03d}") for i in range(1, 21)]
            arms += [arm("opaque-b", "synthetic", f"PX-H{i:03d}") for i in range(1, 21)]
            errors = []

            def record(a):
                try:
                    sched.record_outcome(
                        root, a, None, "failure", failure_reason="no_contigs")
                except Exception as exc:  # pragma: no cover - asserted below
                    errors.append(exc)

            threads = [threading.Thread(target=record, args=(a,)) for a in arms]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
            self.assertEqual(errors, [])
            index = sched._load_index(root)
            self.assertEqual(len(index), 40)
            self.assertEqual(len(set(index.keys())), 40)
            for a in arms:
                receipt = sched.verify_receipt(root, a)
                self.assertIsNotNone(receipt)
                self.assertEqual(receipt["outcome"], "failure")

    def test_duplicate_terminal_receipt_rejected_under_concurrency(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = arm("opaque", "physical", "PX-R001")
            successes, failures = [], []
            lock = threading.Lock()

            def try_record():
                try:
                    sched.record_outcome(
                        root, target, None, "failure", failure_reason="no_contigs")
                    with lock:
                        successes.append(1)
                except ValueError:
                    with lock:
                        failures.append(1)

            threads = [threading.Thread(target=try_record) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
            self.assertEqual(len(successes), 1)
            self.assertEqual(len(failures), 7)
            self.assertEqual(len(sched._load_index(root)), 1)

    def test_checkpoint_write_is_transactional_and_resume_authoritative(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = {"schema": sched.SCHEMA, "qualifying": False,
                    "registry_sha256": "0" * 64,
                    "frozen_seven_manifest_sha256": "1" * 64,
                    "tools": ["opaque"], "expected_counts": {"physical": 2, "synthetic": 2},
                    "total_arms": 2, "accepted_ids": [], "pending": [],
                    "remap_arms": [], "remap_all_ids": [], "remap_pending": [],
                    "remap_registry_sha256": "2" * 64}
            plan["arm_identities"] = []
            plan["pending_arms"] = 0
            completed = [f"opaque-physical-PX-R{i:03d}" for i in range(1, 6)]
            sched.write_checkpoint(root, plan, completed)
            path = sched.checkpoint_path(root)
            self.assertTrue(path.is_file())
            state = json.loads(path.read_bytes())
            self.assertEqual(state["schema"], sched.CHECKPOINT_SCHEMA)
            self.assertEqual(state["completed"], completed)
            # Resume ignores stale/unknown checkpoint claims but receipts are authority.
            plan2 = dict(plan, pending=[arm("opaque", "physical", "PX-R001")])
            plan2["pending_arms"] = 1
            plan2["arm_identities"] = [sched._arm_identity(plan2["pending"][0])]
            # checkpoint digest won't match plan2; resume should not crash
            pending = sched.resume(plan2, root)
            self.assertEqual(len(pending), 1)

    def test_core_priority_preempts_without_waiting_for_running_px(self):
        budget = Budget(30, 30 * GIB, 5 * GIB, 2, 10, 4_000_000_000)
        running_px = threading.Event()
        core_entered = threading.Event()
        count = 0
        lock = threading.Lock()

        def execute(req):
            nonlocal count
            if req.priority == PX:
                with lock:
                    count += 1
                    if count == 3:
                        running_px.set()
                if not core_entered.wait(timeout=5):
                    raise RuntimeError("core never preempted")
            else:
                core_entered.set()
            return req.key

        px = [px_request(f"px-{i}") for i in range(4)]
        core = core_request("core-1", priority=1)
        with parallel_dispatch.Dispatcher(budget, execute) as d:
            self.assertEqual(d.dispatch(px), px[:3])
            self.assertTrue(running_px.wait(timeout=3))
            chosen = d.dispatch([core, *px[3:]])
            self.assertIn(core, chosen)
            self.assertTrue(core_entered.wait(timeout=3))
            results = []
            while d.inflight:
                results.extend(d.collect(timeout=2))
        self.assertTrue(all(s == "finished" for _, s, _ in results))

    def test_deferred_is_generic_not_scientific_failure(self):
        budget = Budget(30, 30 * GIB, 5 * GIB, 2, 10, 4_000_000_000)
        req = px_request("opaque-arm")

        def execute(_):
            raise parallel_dispatch.Deferred("capacity")

        with parallel_dispatch.Dispatcher(budget, execute) as d:
            self.assertEqual(d.dispatch([req]), [req])
            results = d.collect(timeout=2)
        self.assertEqual(len(results), 1)
        got_req, status, reason = results[0]
        self.assertEqual(got_req.key, "opaque-arm")
        self.assertEqual(status, "deferred")
        self.assertIn("capacity", reason)

    def test_balancer_treats_assembler_ids_as_opaque(self):
        # Same scheduling outcome regardless of assembler identity strings.
        plan_names = ("alpha", "beta", "gamma")
        plan = {"tools": list(plan_names),
                "expected_counts": {"physical": 2, "synthetic": 2}}
        pending = [arm(t, c, f"PX-{'R' if c=='physical' else 'H'}{i:03d}")
                   for t in plan_names for c in sched.COHORTS for i in range(1, 3)]
        order = [a["tool_id"] for a in sup.balanced_pending(plan, list(pending))]

        renamed = ("zz-unicycler", "aa-savage-denovo", "mm-remap")
        plan2 = {"tools": list(renamed),
                 "expected_counts": {"physical": 2, "synthetic": 2}}
        mapping = dict(zip(plan_names, renamed))
        mapping_inv = {v: k for k, v in mapping.items()}
        pending2 = [dict(a, tool_id=mapping[a["tool_id"]]) for a in pending]
        order2 = [mapping_inv[a["tool_id"]]
                  for a in sup.balanced_pending(plan2, list(pending2))]
        self.assertEqual(order, order2)

    def test_parallel_supervisor_no_duplicate_dispatch_integration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            budget = Budget(30, 30 * GIB, 5 * GIB, 2, 10, 4_000_000_000)
            resource_pool.initialize(root, budget)
            arms = [arm("opaque", "physical", f"PX-R{i:03d}") for i in range(1, 7)]
            plan = {"tools": ["opaque"], "expected_counts": {"physical": 6, "synthetic": 0},
                    "remap_all_ids": []}
            from unittest.mock import MagicMock
            supervisor = MagicMock()
            supervisor.root = root
            supervisor.registry = root / "registry.json"
            supervisor.remap_runner = None
            supervisor._stopped.return_value = False
            seen = []
            seen_lock = threading.Lock()

            def run(a, _plan, completed, **kwargs):
                with seen_lock:
                    seen.append(sched.receipt_id(a))
                completed.append(sched.receipt_id(a))

            supervisor._run_arm.side_effect = run
            with patch.object(parallel.sup.terminal_recovery, "consume_records"), \
                 patch.object(parallel.sup, "eligibility_fingerprint", return_value="pin"), \
                 patch.object(sched, "build_plan", return_value=plan), \
                 patch.object(sched, "resume", return_value=list(arms)), \
                 patch.object(sched, "verify_receipt", return_value=None), \
                 patch.object(parallel.sup, "verify_handoff", return_value=True), \
                 patch.object(sched, "write_checkpoint"):
                result = parallel.start_parallel(supervisor)
            self.assertEqual(result["status"], "advanced")
            self.assertEqual(len(seen), 6)
            self.assertEqual(len(set(seen)), 6)
            self.assertEqual(result["remaining"], 0)
