"""Focused proofs for PR624 remap scheduling on current main.

Source-only; no live service, STOP, lease, registry, receipt or site mutation.
"""
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assembler_bench import px_cohort_scheduler as sched
from assembler_bench import px_execution as exe
from assembler_bench import px_remap_dispatch as dispatch
from assembler_bench import remap_guarded_exec as gexec
from assembler_bench import remap_runner
from fail_closed_guard import natural_exit

from benchmarks.test_remap_pilot_controller import make_plan

ROOT = Path(__file__).resolve().parents[1]
REMAP_REGISTRY = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r002-remap-registry-intent018-dc4d2507.json")
PX_REGISTRY = Path(
    "/workspace/ivanka-exploratory-ten-20261121/"
    "private-frozen-ten-pilot-registry-20gib-unicycler-canonical-20261128.json")
R001_RECEIPT = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r001-remap015ycf-attempt/receipt.json")


class DispatchWiringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        panel = self.root / "panel.json"
        panel.write_bytes(b'{"cases":[]}\n')
        self.grant = {
            "schema": dispatch.GRANT_SCHEMA,
            "operator": "px-remap-owner",
            "aliases": ["R001"],
            "cohorts": [],
            "panel_path": str(panel),
            "panel_sha256": hashlib.sha256(panel.read_bytes()).hexdigest(),
            "acceptance_effect": "none",
            "expires_at_utc": 2000,
        }
        # The hermetic fixture substitutes its own panel bytes for the frozen
        # scoring panel; the pin check itself is proved in GrantPanelPinTests.
        self.panel_pin = patch.object(
            dispatch.remap_runner, "PANEL_SHA256", self.grant["panel_sha256"])
        self.panel_pin.start()
        self.addCleanup(self.panel_pin.stop)
        self.config = dispatch.cli.ReadinessConfig(
            storage_conf=self.root / "storage.conf")
        self.config.storage_conf.write_text(
            "[storage]\ngraphroot = '/tmp/px-store'\n"
            "runroot = '/tmp/px-run'\n")

    def _dispatch(self, **kwargs):
        grant_path = self.root / "remap-grant.json"
        grant_path.write_text(json.dumps(self.grant))

        class Probes:
            def lock_free(self, path):
                return True

            def watchdog(self, path, graphroot, snapshot=None):
                return {"ready": True}

        return dispatch.RemapDispatch(
            self.root, grant_path=grant_path, config=self.config,
            probes=Probes(), clock=lambda: 1000.0, **kwargs)

    def test_default_grant_and_honest_precheck_no_space(self):
        grant_path = self.root / "remap-grant.json"
        grant_path.write_text(json.dumps(self.grant))
        service = dispatch.RemapDispatch(
            self.root, grant_path=grant_path, config=self.config)
        self.assertEqual(service.grant_path, grant_path)
        with (patch.object(service.probes, "lock_free", return_value=True),
              patch.object(service.probes, "watchdog",
                           return_value={"ready": True}),
              patch("shutil.disk_usage",
                    side_effect=AssertionError("space query forbidden")),
              patch("os.statvfs",
                    side_effect=AssertionError("space query forbidden")),
              patch("fail_closed_guard.disk.check_reserve",
                    side_effect=AssertionError("space query forbidden"))):
            self.assertEqual(service._precheck("px-remap-owner",
                                               global_stop_path=self.root / "STOP"), [])
            stop = self.root / "STOP"
            stop.write_text("p1-owner\n")
            self.assertEqual(service._precheck("px-remap-owner",
                                               global_stop_path=stop),
                             ["global_stop_armed"])

    @unittest.skipUnless(R001_RECEIPT.is_file(), "R001 receipt not present")
    def test_genuine_r001_import_is_byte_exact_and_non_overwriting(self):
        arm = {
            "alias": "R001", "cohort": "physical",
            "input_sha256": {
                "R1": "680e9daf815205f166731de6b986bce3a67a1f4a83fee5dffce6b0bb7dd41862",
                "R2": "95717103a1462813a1e05bda79b75e82f165976c62b8fd7d178cb69ca39f468f",
            },
            "manifest_sha256": "0458bf5e59daf575203594355fac7a5f81f27a07ef80c61e43121dd201074ca8",
            "source_commit": "8458f9e5d34c39a6694b1fb6a40e055d7ce89553",
            "image_sha256": "e48989b92e8e2bc9574f98437f567c5704575f56d9efe1d9b0211eedd9c53c0d",
            "image_digest": "sha256:d161883f540f2aa188efac5107fb2797cd351e0268e6c5fb4144de81f1115dda",
        }
        blob = R001_RECEIPT.read_bytes()
        written = sched.import_genuine_remap_receipt(self.root, arm, R001_RECEIPT)
        self.assertEqual(written.read_bytes(), blob)
        self.assertEqual(sched.import_genuine_remap_receipt(
            self.root, arm, R001_RECEIPT).read_bytes(), blob)


class GrantPanelPinTests(unittest.TestCase):
    """A grant may name only the frozen scoring panel, never a work manifest."""

    SCHEDULING_MANIFEST = (
        "d976ce0ab3603a0733a58e4a435f3beb8dade25f19e3ea640dfab5525ea8562e")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.panel = self.root / "panel.json"
        self.panel.write_bytes(b'{"cases":[]}\n')
        self.grant = {
            "schema": dispatch.GRANT_SCHEMA,
            "operator": "px-remap-owner",
            "aliases": ["R001"],
            "cohorts": [],
            "panel_path": str(self.panel),
            "panel_sha256": hashlib.sha256(self.panel.read_bytes()).hexdigest(),
            "acceptance_effect": "none",
            "expires_at_utc": 2000,
        }
        self.grant_path = self.root / "remap-grant.json"

    def _service(self, **kwargs):
        self.grant_path.write_text(json.dumps(self.grant))
        config = dispatch.cli.ReadinessConfig(
            storage_conf=self.root / "storage.conf")
        config.storage_conf.write_text(
            "[storage]\ngraphroot = '/tmp/px-store'\n"
            "runroot = '/tmp/px-run'\n")
        return dispatch.RemapDispatch(
            self.root, grant_path=self.grant_path, config=config,
            clock=lambda: 1000.0, **kwargs)

    def test_scheduling_manifest_is_rejected_before_any_spawn(self):
        self.grant["panel_sha256"] = self.SCHEDULING_MANIFEST
        called = []

        def forbidden(*args, **kwargs):
            called.append(True)
            raise AssertionError("spawn must not run")

        service = self._service(execute=forbidden)
        with (patch.object(remap_runner, "PANEL_SHA256",
                           "018f6ab2e28a6abbbc2ba9dbaa522a42c8c45531276530a8956489f8e21cc4a8"),
              patch.object(dispatch.cli, "digest_file",
                           side_effect=AssertionError("panel file read"))):
            with self.assertRaisesRegex(ValueError, "frozen scoring panel"):
                service._grant("R001")
        self.assertEqual(called, [])

    def test_exact_frozen_scoring_panel_pin_is_accepted(self):
        called = []

        def forbidden(*args, **kwargs):
            called.append(True)
            raise AssertionError("spawn must not run")

        service = self._service(execute=forbidden)
        with patch.object(remap_runner, "PANEL_SHA256",
                          self.grant["panel_sha256"]):
            operator, panel, expires = service._grant("R001")
        self.assertEqual(operator, "px-remap-owner")
        self.assertEqual(panel, self.panel)
        self.assertEqual(expires, 2000)
        self.assertEqual(called, [])


class PublicPlanTests(unittest.TestCase):
    @unittest.skipUnless(REMAP_REGISTRY.is_file() and PX_REGISTRY.is_file(),
                         "private registries not present")
    def test_enabled_plan_has_662_private_path_free_arms(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            shutil.copyfile(REMAP_REGISTRY, root / sched.REMAP_REGISTRY_NAME)
            plan = sched.build_plan(PX_REGISTRY, exe.load_cohort(), root)
            arms = plan["remap_arms"]
            self.assertEqual(len(arms), 662)
            self.assertEqual(len({sched.receipt_id(a) for a in arms}), 662)
            blob = json.dumps(plan, sort_keys=True)
            for token in ("/workspace", "/home/", ".fastq", "patient_id"):
                self.assertNotIn(token, blob)


class ActiveArmBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.case, self.plan = make_plan(self.root / "real", alias="R001", cohort="real")
        self.manifest = {
            "schema": gexec.BINDING_SCHEMA,
            "manifest_sha256": gexec.ORIGINAL_MANIFEST_SHA256,
            "physical_manifest_sha256": "1" * 64,
            "synthetic_cohort_sha256": "2" * 64,
            "truth_opened": False,
            "cases": [{"alias": "R001", "cohort": "real",
                       "read_sha256": dict(self.plan["inputs"]["read_sha256"]),
                       "source_verified": True}],
        }

    def test_foreign_pilot_stop_owner_refuses_before_spawn(self):
        root = self.root / "owner"
        root.mkdir(parents=True)
        pilot_stop = root / "STOP"
        gexec.stop.arm(pilot_stop, "other-owner")
        called = []

        def forbidden(*args, **kwargs):
            called.append(True)
            raise AssertionError("spawn must not run")

        state = gexec.run_guarded_case(
            self.plan, self.manifest, output_dir=root / "out",
            attempt_dir=root / "attempt", owner="remap-owner",
            stop_path=pilot_stop,
            watchdog_ready=lambda: {"ready": True, "identity_bound": True,
                                    "pid_ns": 4242, "starttime": 111},
            spawn=forbidden, guard_root=root, disk_path=root,
            disk_usage=lambda p: None, sleep=lambda s: None)
        self.assertEqual(state["status"], "failed")
        self.assertIn("stop_owner_unauthorized", str(state.get("failure_reason")))
        self.assertEqual(called, [])

    def test_global_stop_mid_arm_finishes_naturally(self):
        root = self.root / "mid"
        root.mkdir(parents=True)
        pilot_stop = root / "STOP"
        gexec.stop.arm(pilot_stop, "remap-owner")
        global_stop = root / "GLOBAL_STOP"
        cid = "a" * 64
        proof = {"cid": cid, "container_removed": True,
                 "fresh_absence_check": True, "kernel_enforcement": False}
        record = {"pid": 4242, "starttime": 111, "pid_ns": 4242,
                  "rss": 3_000_000_000, "cmdline_sha": "c" * 64}
        controller = {"pid": 777, "starttime": 999, "pid_ns": 777,
                      "rss": 1024, "cmdline_sha": "d" * 64}

        class FakeProc:
            def __init__(self):
                self.polls = 0

            def poll(self):
                self.polls += 1
                return 0 if self.polls >= 2 else None

        def fake_spawn(plan, cidfile, env, stdout, stderr, groot):
            Path(cidfile).write_text(cid + "\n")
            return FakeProc()

        def ready():
            global_stop.write_text("p1-owner\n")
            return {"ready": True, "identity_bound": True,
                    "pid_ns": 4242, "starttime": 111}

        attempt = root / "attempt"
        attempt.mkdir(parents=True)
        (attempt / "timing.json").write_text(json.dumps({
            "exit_code": 0, "timing_origin": gexec.TIMING_ORIGIN,
            "seconds": 1.0}))

        with (patch.object(gexec.binding, "inspect_pid", return_value=4242),
              patch.object(gexec.proc, "snapshot",
                           side_effect=lambda: {4242: record,
                                                os.getpid(): controller}),
              patch.object(gexec.teardown, "stop_cid", return_value=proof),
              patch.object(natural_exit, "wait_and_attest",
                           return_value={"cid": cid, "returncode": 0,
                                         "method": "exact_cid_inspect",
                                         "absence_proof": {
                                             "observed_absent": True,
                                             "inspected_absent_twice": True},
                                         "kernel_enforcement": False}),
              patch.object(gexec.pilot, "ROOT", root),
              patch.object(gexec.pilot, "STORE", str(root / "store")),
              patch.object(gexec.pilot, "command",
                           side_effect=lambda argv, env: "" if argv[1] == "ps"
                           else str(root / "store"))):
            state = gexec.run_guarded_case(
                self.plan, self.manifest, output_dir=root / "out",
                attempt_dir=attempt, owner="remap-owner", stop_path=pilot_stop,
                watchdog_ready=ready, spawn=fake_spawn, guard_root=root,
                disk_path=root, disk_usage=lambda p: None,
                global_stop_path=global_stop, sleep=lambda s: None)
        self.assertEqual(state["status"], "finished", str(state))
        self.assertEqual(global_stop.read_text(), "p1-owner\n")


class CrossCohortFairnessTests(unittest.TestCase):
    def test_remap_joins_both_cohorts_after_physical_streams_drain(self):
        from assembler_bench import px_supervisor as sup
        tools = ["skesa", "unicycler"]
        expected = {"physical": 2, "synthetic": 3}
        plan = {"tools": tools, "expected_counts": expected}
        pending = []
        for tool in tools:
            for _ in range(2 if tool == "skesa" else 1):
                pending.append({"tool_id": tool, "cohort": "synthetic"})
        for cohort in ("physical", "synthetic"):
            pending.append({"tool_id": sched.REMAP_TOOL_ID, "cohort": cohort})
        order = list(sup.balanced_pending(plan, pending))
        self.assertEqual(len(order), len(pending))
        self.assertTrue(any(a["tool_id"] == sched.REMAP_TOOL_ID
                            and a["cohort"] == "physical" for a in order))
        self.assertTrue(any(a["tool_id"] == sched.REMAP_TOOL_ID
                            and a["cohort"] == "synthetic" for a in order))
        self.assertTrue(any(a["cohort"] == "synthetic" for a in order))


if __name__ == "__main__":
    unittest.main()
