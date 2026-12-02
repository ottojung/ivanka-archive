"""Hermetic tests for concurrency-safe multi-lease admission and resource hierarchy.

Covers founder decision 2026-12-01: work-conserving preemptible balancer,
opaque assembler identities, P0>P1>P2 precedence, no PX wait for core,
idle CPU priority, bounded independent leases, real memory reservation for
core, no free-disk-space admission gate, exact receipt ownership, no
duplicate dispatch, safe immutable profile, no pause before timeout layers
account for suspension.
"""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fail_closed_guard import lease, resource_pool
from fail_closed_guard.errors import GuardExceeded
from fail_closed_guard.resource_budget import Budget, CORE, PX, Request, GIB
from benchmarks.kernel_accounting.profile import ResourceProfile


def _budget(**kw):
    defaults = dict(logical_cpus=30, memory_bytes=30 * GIB,
                    overhead_bytes=7 * GIB, core_slots=3,
                    threads=10, arm_memory_bytes=4 * GIB)
    defaults.update(kw)
    return Budget(**defaults)


def _req(key, priority, *, threads=10, memory=4 * GIB, background=None):
    if background is None:
        background = priority == PX
    return Request(key, priority, ResourceProfile(threads, memory, background))


class NoFreeDiskAdmissionGateTests(unittest.TestCase):
    def test_admit_reserve_ignores_low_free_space(self):
        from assembler_bench import exploratory_space as space
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            store = Path(td) / "store"
            ws = Path(td) / "ws"
            for p in (root, store, ws):
                p.mkdir()
            baseline = {
                "schema": "ivanka.exploratory.storage-baseline.v1",
                "root": str(root.resolve()),
                "image_store": str(store.resolve()),
                "workspace": str(ws.resolve()),
                "frozen_manifest_sha256": "abc",
                "active_job": None,
            }
            registry = {"policy": {
                "dedicated_image_store_root": str(store.resolve()),
                "frozen_seven_manifest_sha256": "abc",
                "min_workspace_free_bytes": 10**18,  # absurdly large
            }}
            # Intent 018: no free-space gate, even with absurd reserve configured.
            result = space.admit_reserve(registry, baseline, root, store, ws, 1024**3)
            self.assertEqual(result["admitted_reservation_bytes"], 1024**3)
            self.assertIsNone(result["free_bytes"])

    def test_admit_audit_does_not_gate_on_free_space(self):
        from assembler_bench import exploratory_space as space
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            store = Path(td) / "store"
            ws = Path(td) / "ws"
            for p in (root, store, ws):
                p.mkdir()
            baseline = {
                "schema": "ivanka.exploratory.storage-baseline.v1",
                "root": str(root.resolve()),
                "image_store": str(store.resolve()),
                "workspace": str(ws.resolve()),
                "base_store_bytes": 0,
                "frozen_manifest_sha256": "abc",
                "active_job": None,
            }
            registry = {"policy": {
                "dedicated_image_store_root": str(store.resolve()),
                "frozen_seven_manifest_sha256": "abc",
                "min_workspace_free_bytes": 10**18,
            }}
            with mock.patch.object(space, "allocated", return_value=0), \
                 mock.patch.object(space, "allocated_optional", return_value=0):
                result = space.admit(registry, baseline, root, store, ws, 1024**3)
            self.assertEqual(result["admitted_reservation_bytes"], 1024**3)
            self.assertIsNone(result["free_bytes"])

    def test_initial_does_not_gate_on_free_space(self):
        from assembler_bench import exploratory_space as space
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            store = Path(td) / "store"
            ws = Path(td) / "ws"
            for p in (root, store, ws):
                p.mkdir()
            registry = {"policy": {
                "dedicated_image_store_root": str(store.resolve()),
                "frozen_seven_manifest_sha256": "abc",
                "min_workspace_free_bytes": 10**18,
            }}
            with mock.patch.object(space, "allocated", return_value=0):
                result = space.initial(root, store, ws, registry)
            self.assertEqual(result["schema"], "ivanka.exploratory.storage-baseline.v1")


class ResourceHierarchyTests(unittest.TestCase):
    def test_core_priority_precedence(self):
        b = _budget()
        px = _req("px:1", PX)
        p2 = _req("core:p2", 2)
        p1 = _req("core:p1", 1)
        p0 = _req("core:p0", 0)
        chosen = b.decide([], [px, p2, p1, p0])
        self.assertEqual([r.priority for r in chosen[:3]], [0, 1, 2])

    def test_core_never_waits_for_running_px_memory_reserved(self):
        # Budget reserves core_slots memory; PX cannot consume core reservation.
        b = _budget(logical_cpus=30, memory_bytes=30 * GIB, overhead_bytes=7 * GIB,
                    core_slots=3, threads=10, arm_memory_bytes=4 * GIB)
        # Fill PX slots
        px_active = [_req(f"px:{i}", PX) for i in range(b.background_slots)]
        # Core should still be admissible because core memory is reserved.
        core = _req("core:0", 0)
        chosen = b.decide(px_active, [core])
        self.assertEqual([r.key for r in chosen], ["core:0"])

    def test_px_cannot_take_core_memory_reservation(self):
        # Memory only allows core_slots+background_slots by budget; core reserved.
        b = _budget(logical_cpus=40, memory_bytes=23 * GIB, overhead_bytes=3 * GIB,
                    core_slots=3, threads=10, arm_memory_bytes=4 * GIB)
        # 3*4 core + 2*4 px + 3 overhead = 23 GiB exactly
        self.assertEqual(b.background_slots, 2)
        px = [_req(f"px:{i}", PX) for i in range(3)]
        chosen = b.decide([], px)
        self.assertEqual(len(chosen), 2)

    def test_budget_rejects_overcommitted_memory(self):
        with self.assertRaises(ValueError):
            Budget(logical_cpus=30, memory_bytes=10 * GIB, overhead_bytes=7 * GIB,
                   core_slots=3, threads=10, arm_memory_bytes=4 * GIB)

    def test_opaque_identities_no_assembler_preference(self):
        b = _budget()
        # Keys are opaque; ordering among same priority is input order.
        a = _req("opaque:zzz", PX)
        c = _req("opaque:aaa", PX)
        chosen = b.decide([], [a, c])
        self.assertEqual([r.key for r in chosen], ["opaque:zzz", "opaque:aaa"])


class ResourceProfileTests(unittest.TestCase):
    def test_profile_is_immutable(self):
        p = ResourceProfile(10, 4 * GIB, True)
        with self.assertRaises(Exception):
            p.threads = 2  # frozen dataclass

    def test_px_profile_is_background(self):
        req = _req("px:1", PX)
        self.assertTrue(req.profile.background)

    def test_core_profile_is_not_background(self):
        req = _req("core:1", 1)
        self.assertFalse(req.profile.background)

    def test_profile_applies_cpu_idle_and_weight(self):
        with tempfile.TemporaryDirectory() as td:
            cg = Path(td)
            # simulate empty cgroup
            (cg / "cgroup.events").write_text("populated 0\n")
            for name, val in [("cpu.max", ""), ("memory.max", ""), ("cpu.idle", ""), ("io.weight", "")]:
                (cg / name).write_text(val)
            # make writes read back by patching write_text/read_text behavior
            written = {}
            real_write = Path.write_text
            real_read = Path.read_text
            def fake_write(self, data, *a, **k):
                written[self.name] = data
                return real_write(self, data, *a, **k)
            def fake_read(self, *a, **k):
                if self.name in written:
                    return written[self.name]
                return real_read(self, *a, **k)
            p = ResourceProfile(10, 4 * GIB, True)
            with mock.patch.object(Path, "write_text", fake_write), \
                 mock.patch.object(Path, "read_text", fake_read):
                result = p.apply(cg)
            self.assertEqual(written["cpu.idle"], "1")
            self.assertIn("10", written["io.weight"])
            self.assertEqual(result["controls"]["cpu.max"], "1000000 100000")

    def test_profile_rejects_nonempty_cgroup(self):
        with tempfile.TemporaryDirectory() as td:
            cg = Path(td)
            (cg / "cgroup.events").write_text("populated 1\n")
            p = ResourceProfile(10, 4 * GIB, True)
            with self.assertRaises(ValueError):
                p.apply(cg)


class MultiLeaseAdmissionTests(unittest.TestCase):
    def test_multiple_active_leases_allowed_with_independent_owners(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {"PATH": os.environ.get("PATH", "")}
            # Acquire two leases - journal allows multiple active leases.
            lease.acquire(root, "L1", "pilot", owner="A", cid="a" * 64)
            lease.acquire(root, "L2", "pilot", owner="B", cid="b" * 64)
            table = lease.latest(lease.events(root))
            self.assertEqual(table["L1"]["state"], "active")
            self.assertEqual(table["L2"]["state"], "active")

    def test_release_requires_exact_owner(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            lease.acquire(root, "L1", "pilot", owner="A", cid="a" * 64)
            with self.assertRaises(GuardExceeded):
                lease.release(root, "L1", owner="B", cid="a" * 64,
                              proof={"stopped": True})
            # Correct owner releases
            lease.release(root, "L1", owner="A", cid="a" * 64,
                          proof={"stopped": True})
            self.assertEqual(lease.latest(lease.events(root))["L1"]["state"], "released")

    def test_duplicate_dispatch_prevented_by_budget_key(self):
        b = _budget()
        a = _req("same", PX)
        a2 = _req("same", PX)
        chosen = b.decide([], [a, a2])
        self.assertEqual(len(chosen), 1)

    def test_no_duplicate_active_claim_key(self):
        b = _budget()
        a = _req("same", PX)
        a2 = _req("same", PX)
        with self.assertRaises(ValueError):
            b.decide([a, a2], [])

    def test_resource_pool_rejects_invalid_budget(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with self.assertRaises(ValueError):
                resource_pool.initialize(root, "bad")


class WatchdogTimeoutSemanticsTests(unittest.TestCase):
    def test_no_pause_in_resource_profile_apply(self):
        # Profile applies cpu.idle/weight, never freezer. Pause is deferred.
        import inspect
        src = inspect.getsource(ResourceProfile.apply)
        self.assertNotIn("freezer", src)
        self.assertNotIn("cgroup.freeze", src)
        self.assertIn("cpu.idle", src)


class ParallelDispatchIntegrityTests(unittest.TestCase):
    def test_request_key_is_opaque_receipt_identity(self):
        from assembler_bench import px_parallel_supervisor as par
        from assembler_bench import px_cohort_scheduler as sched
        arm = {"tool_id": "spades", "cohort": "physical", "alias": "PX-R001",
               "source_commit": "s", "adapter_commit": "a",
               "image_sha256": "i", "input_sha256": "in"}
        key = par.request_key(arm)
        self.assertTrue(key.startswith("px:"))
        self.assertIn(sched.receipt_id(arm), key)

    def test_no_duplicate_dispatch_in_parallel_scheduler(self):
        # Dispatcher should not dispatch same key twice; budget.decide enforces.
        b = _budget()
        r = _req("px:arm1", PX)
        chosen = b.decide([r], [r])
        self.assertEqual(chosen, [])


if __name__ == "__main__":
    unittest.main()
