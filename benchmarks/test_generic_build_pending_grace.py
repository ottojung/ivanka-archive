"""Live-fixture proof for exact-group builds: non-null RSS, observer, teardown.

No live PX root, STOP, lease journal, podman store or frozen receipt is used.
The child is a real local process with a real /proc identity; only podman
namespace inspection and storage cleanup are injected. Founder Intent 018:
no available-space query is made anywhere.
"""
import copy
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from assembler_bench.exploratory_policy import checked
from assembler_bench.exploratory_runtime import launch
from fail_closed_guard import binding, heartbeat, lease, proc, watchdog
from fail_closed_guard.errors import GuardExceeded

REG = Path(__file__).parent / "assembler_bench/exploratory_candidates.json"
DIGEST = "a" * 64


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = self.root / "store"
        self.store.mkdir()
        self.graphroot = str(self.store / "store")
        self.conf = self.root / "storage.conf"
        self.conf.write_text(
            '[storage]\ndriver = "overlay"\ngraphroot = "%s"\nrunroot = "%s"\n'
            % (self.graphroot, self.store / "run"))
        self.env = {"CONTAINERS_STORAGE_CONF": str(self.conf)}
        policy = copy.deepcopy(checked(REG))
        policy["policy"]["dedicated_podman_storage_conf"] = str(self.conf)
        policy["policy"]["dedicated_image_store_root"] = str(self.store)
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
        self.policy = policy
        self.namespace = patch.object(
            binding, "command",
            side_effect=lambda argv, env, timeout=15: (
                self.graphroot if argv[1] == "info" else ""))
        self.namespace.start()
        self.addCleanup(self.namespace.stop)

    def policy_patch(self):
        return patch("assembler_bench.exploratory_runtime.setup.checked",
                     return_value=self.policy)

    def wait_bound(self, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for event in lease.events(self.root):
                if (event.get("mode") == "build"
                        and event.get("pgid") == event.get("pid")
                        and event.get("storage_conf_sha256")):
                    return str(event["lease"])
            time.sleep(0.02)
        raise AssertionError("no exact build-group binding observed")

    def test_pending_group_requires_live_controller_and_bounded_grace(self):
        lease.acquire(self.root, "builder", "build", group_bound=True)
        heartbeat.ping(self.root, storage_conf=self.conf,
                       graphroot=self.graphroot, env=self.env)
        heartbeat.emit(self.root, "builder", pid=os.getpid(),
                       table=proc.snapshot())
        observed = watchdog.check_once(
            self.root, "builder", storage_conf=self.conf,
            graphroot=self.graphroot, env=self.env,
            snapshot=proc.snapshot, namespace_cache={},
            measure=lambda: (_ for _ in ()).throw(
                AssertionError("capacity query")),
            stop=lambda pgid: (_ for _ in ()).throw(
                AssertionError("healthy arm must not be stopped")))
        self.assertEqual(observed["result"], "observing")
        self.assertEqual(watchdog.read_evidence(self.root), [])
        # Expired pre-bind grace fails closed with no teardown claim.
        with self.assertRaises(GuardExceeded) as caught:
            watchdog.check_once(
                self.root, "builder", storage_conf=self.conf,
                graphroot=self.graphroot, env=self.env,
                snapshot=proc.snapshot, namespace_cache={},
                startup_bind_grace=0,
                measure=lambda: (_ for _ in ()).throw(
                    AssertionError("capacity query")))
        self.assertEqual(caught.exception.reason, "binding_unavailable")
        self.assertEqual(watchdog.read_evidence(self.root)[-1]["action"], "none")

    def test_longer_live_build_group_has_rss_observer_and_teardown(self):
        proof = {"removed_external_build_containers": [],
                 "dedicated_store_bytes_after_cleanup": 0}
        heartbeat.ping(self.root, storage_conf=self.conf,
                       graphroot=self.graphroot, env=self.env)
        argv = [sys.executable, "-c",
                "import time; b=bytearray(48*1024*1024); time.sleep(1.5); "
                "print(len(b))"]
        errors = []
        receipts = []

        def run():
            try:
                with self.policy_patch(), patch.dict(
                        os.environ, {"WATCHDOG_ARMED": "1"}), patch(
                        "assembler_bench.exploratory_runtime.launch.clean_stopped_build",
                        return_value=proof), patch(
                        "assembler_bench.exploratory_space.available",
                        side_effect=AssertionError("capacity query")):
                    receipts.append(launch.operate(
                        REG, self.baseline, "skesa", "build", argv, 0))
            except BaseException as exc:
                errors.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        try:
            worker = self.wait_bound()
        except AssertionError:
            raise AssertionError("errors=%r events=%r" % (
                errors, [dict(e) for e in lease.events(self.root)]))
        observed = watchdog.check_once(
            self.root, worker, storage_conf=self.conf,
            graphroot=self.graphroot, env=self.env,
            heartbeat_path=heartbeat.path(self.root, worker),
            snapshot=proc.snapshot, namespace_cache={},
            measure=lambda: (_ for _ in ()).throw(
                AssertionError("capacity query")),
            stop=lambda pgid: (_ for _ in ()).throw(
                AssertionError("healthy arm must not be stopped")))
        self.assertEqual(observed["result"], "observing")
        self.assertEqual(observed["lease_state"], "bound_group")
        thread.join(timeout=30)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [], errors)
        result = receipts[0]
        self.assertEqual(result["status"], "finished")
        self.assertIsInstance(result["peak_rss_bytes"], int)
        self.assertGreater(result["peak_rss_bytes"], 0)
        self.assertTrue(result["guard_result"]["teardown"]["stopped"])
        latest = lease.latest(lease.events(self.root)).get(worker)
        self.assertEqual(latest.get("state"), "released")
        self.assertEqual(watchdog.read_evidence(self.root), [])


if __name__ == "__main__":
    unittest.main()
