"""Adversarial proofs that the PX supervisor stays inert until handoff."""
import dataclasses
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from assembler_bench import exploratory_policy
from assembler_bench import px_cohort_scheduler as sched
from assembler_bench import px_guard_source as guard_source
from assembler_bench import px_retry_authorization as authz
from assembler_bench import px_supervisor as sup
from assembler_bench import remap_diagnostic
from assembler_bench import px_execution
from assembler_bench import px_remap_dispatch as dispatch
from assembler_bench import remap_pilot_cli as cli
from assembler_bench import remap_pilot_controller as ctl
from assembler_bench import remap_runner
from fail_closed_guard import heartbeat

ROOT = Path(__file__).resolve().parents[1]
GUARD_FIXTURE = ROOT / "benchmarks" / "fixtures" / "px_guard_pins"
OPERATOR = "px-integration-test-owner"
REGISTRY = ROOT / "benchmarks/assembler_bench/exploratory_candidates.json"
TOOLS = ("skesa", "minia")


def _fixture_pins(**hashes):
    """Patch the pinned upstream artifact hashes for a hermetic fixture."""
    import unittest.mock as mock
    from assembler_bench import px_cohort_scheduler as sched
    return {name: mock.patch.object(sched, name, value)
            for name, value in hashes.items()}


def install_base_pins(testcase, root):
    """Create a hermetic attestation and pin the module to its exact bytes."""
    contract, image_id, hashes = make_base_contract(root)
    for patcher in _fixture_pins(**hashes).values():
        patcher.start()
        testcase.addCleanup(patcher.stop)
    return contract, image_id


def make_base_contract(root, variant=None):
    """Self-consistent hermetic SLSA base attestation + installed-source proof.

    The hashes are pinned into px_cohort_scheduler by install_base_pins, so the
    fixture exercises the real descriptor/provenance/proof logic without
    depending on the private attestation directory.
    """
    import hashlib
    from assembler_bench import remap_runner

    root = Path(root)
    manifest = root / "base-manifest.json"
    config = root / "base-config.json"
    att = root / "base-att-manifest.json"
    slsa = root / "base-slsa.json"
    proof = root / "base-installed-source-proof.json"
    diff_ids = ["sha256:" + ("b" if variant else "a") * 64]
    source_commit = "8458f9e5d34c39a6694b1fb6a40e055d7ce89553"
    workflow_ref = ("cfe-lab/MiCall/.github/workflows/"
                    "build-and-test.yml@refs/heads/master")
    config.write_text(json.dumps({
        "config": {"Labels": {"maintainer": "hermetic upstream"}},
        "rootfs": {"diff_ids": diff_ids}}))
    sha = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
    config_digest = sha(config)
    manifest.write_text(json.dumps({
        "schemaVersion": 2,
        "config": {"mediaType": "application/vnd.oci.image.config.v1+json",
                   "digest": "sha256:" + config_digest},
        "mediaType": "application/vnd.oci.image.manifest.v1+json"}))
    manifest_digest = sha(manifest)
    definition = {
        "externalParameters": {"request": {"root": {
            "configSource": {"path": "Dockerfile"},
            "request": {"args": {
                "vcs:revision": source_commit,
                "vcs:source": "https://github.com/cfe-lab/MiCall"}}}}},
        "internalParameters": {
            "github_workflow_ref": workflow_ref,
            "github_workflow_sha": source_commit}}
    slsa.write_text(json.dumps({
        "predicateType": "https://slsa.dev/provenance/v1",
        "subject": [{"digest": {"sha256": manifest_digest}}],
        "predicate": {"buildDefinition": definition}}))
    slsa_digest = sha(slsa)
    att.write_text(json.dumps({
        "subject": {"digest": "sha256:" + manifest_digest},
        "layers": [{"mediaType": "application/vnd.in-toto+json",
                    "digest": "sha256:" + slsa_digest}]}))
    att_digest = sha(att)
    proof.write_text(json.dumps({
        "schema": "ivanka.px.remap.installed-source.v1",
        "image_id": config_digest,
        "oci_digest": manifest_digest,
        "source_commit": source_commit,
        "workflow_sha": source_commit,
        "verification_method": "in-image-source-bytes-v1",
        "verified_in_image": True,
        "source_files_sha256": {
            "sample.py": remap_runner.SAMPLE_PY_SHA256,
            "projects.json": remap_runner.PROJECTS_JSON_SHA256}}))
    rootfs_layers = hashlib.sha256(
        (json.dumps(diff_ids, sort_keys=True, separators=(",", ":")) + "\n")
        .encode()).hexdigest()
    contract = {
        "schema": "ivanka.px.remap.frozen-base.v1",
        "upstream_base_image_sha256": config_digest,
        "upstream_base_oci_digest": manifest_digest,
        "oci_digest": manifest_digest,
        "upstream_source_commit": source_commit,
        "slsa_sha256": slsa_digest,
        "attestation_manifest_sha256": att_digest,
        "rootfs_layers_sha256": rootfs_layers,
        "installed_source_proof_sha256": sha(proof),
        "forbidden_image_ids": [
            "da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad"],
        "manifest_path": str(manifest), "config_path": str(config),
        "attestation_manifest_path": str(att), "slsa_path": str(slsa),
        "installed_source_proof_path": str(proof)}
    return contract, config_digest, {
        "REMAP_UPSTREAM_MANIFEST_SHA256": manifest_digest,
        "REMAP_UPSTREAM_CONFIG_SHA256": config_digest,
        "REMAP_UPSTREAM_ATTEST_MANIFEST_SHA256": att_digest,
        "REMAP_UPSTREAM_SLSA_SHA256": slsa_digest,
        "REMAP_UPSTREAM_ROOTFS_LAYERS_SHA256": rootfs_layers}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    return path


def cases_for(cohort, r1, r2):
    ids = [f"P{i:03d}" if cohort == "physical" else f"S{i:03d}"
           for i in range(1, sched.EXPECTED_COUNTS[cohort] + 1)]
    canonical = sched.canonical_aliases(ids, cohort)
    return [sched.CasePair(sid, canonical[sid], cohort, r1, r2) for sid in ids]


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.px = self.root / "px"
        self.px.mkdir()
        self.r1 = self.root / "secret-R1.fastq.gz"
        self.r2 = self.root / "secret-R2.fastq.gz"
        self.r1.write_bytes(b"@secret\nACGT\n+\n!!!!\n")
        self.r2.write_bytes(b"@secret\nTGCA\n+\n!!!!\n")
        self.out = self.root / "conseq.csv"
        self.out.write_bytes(b"consensus\n")
        self.policy = patch.object(exploratory_policy, "PROVENANCE_ROOT", self.root)
        self.policy.start()
        self.addCleanup(self.policy.stop)
        self.base_contract, self.base_image_id = install_base_pins(
            self, self.px)
        # Real admission behaviour is proved in test_px_cohort_scheduler; here
        # the supervisor is exercised with a deterministic admitted decision.
        self.admission = patch("assembler_bench.exploratory_space.admit_reserve",
                               return_value={"incremental_bytes": 0,
                                             "free_bytes": 100 * 1024**3,
                                             "admitted_reservation_bytes": 1024**3})
        self.admission.start()
        self.addCleanup(self.admission.stop)

    def source(self):
        return sched.CohortSource(cases_for("physical", self.r1, self.r2),
                                  cases_for("synthetic", self.r1, self.r2))

    def registry(self, tools=TOOLS):
        data = json.loads(REGISTRY.read_text())
        promotions = {}
        for tool in tools:
            item = next(x for x in data["candidates"] if x["id"] == tool)
            receipt = {
                "schema": "ivanka.exploratory.image.receipt.v1",
                "tool_id": tool, "source_commit": item["source_commit"],
                "adapter_commit": data["adapter_branch_commits"][tool],
                "image_sha256": "b" * 64, "qualifying": False,
                "native_binary_sha256": "a" * 64}
            path = write_json(self.root / "receipts" / (tool + ".json"), receipt)
            pilot_receipt = {
                "schema": "ivanka.exploratory.pilot.receipt.v1",
                "tool_id": tool, "source_commit": item["source_commit"],
                "adapter_commit": data["adapter_branch_commits"][tool],
                "image_sha256": "b" * 64, "qualifying": False,
                "physical": {"source_input_sha256": "c" * 64, "status": "success"},
                "synthetic": {"source_input_sha256": "d" * 64, "status": "success"}}
            pilot_path = write_json(
                self.root / "receipts" / (tool + "-pilot.json"), pilot_receipt)
            promotions[tool] = {
                "status": "pilot", "image_sha256": "b" * 64,
                "image_evidence": {"path": str(path), "sha256": sha(path)},
                "pilot_evidence": {"path": str(pilot_path),
                                   "sha256": sha(pilot_path)}}
        for tool, changes in promotions.items():
            item = next(x for x in data["candidates"] if x["id"] == tool)
            item.update(changes)
        return write_json(self.root / "registry.json", data)

    def baseline(self):
        return write_json(self.root / "baseline.json", {
            "schema": "ivanka.exploratory.storage-baseline.v1",
            "root": str(self.px), "image_store": str(self.px),
            "workspace": str(self.root), "base_store_bytes": 0,
            "frozen_manifest_sha256":
                "9db6e1b569b17aed8b7e96abea495b09374e609478834371e2943b16df36884f",
            "active_job": None})

    def supervisor(self, runner, registry=None):
        def diagnostics(root, arm, case, receipt):
            sched.verify_receipt(root, arm)
            sched.write_resource(root, arm, receipt)
        return sup.BackgroundSupervisor(registry or self.registry(), self.baseline(),
                                        self.source(), self.px, runner,
                                        diagnostics=diagnostics)

    def fake_runner(self, calls, stop_after=None):
        seen = {"n": 0}

        def runner(arm, case, *, reserve_bytes):
            calls.append(sched.receipt_id(arm))
            seen["n"] += 1
            if stop_after is not None and seen["n"] >= stop_after:
                (self.px / sup.STOP_FILE).write_text("stop\n")
            return {"outcome": "success", "output_path": self.out,
                    "alias": arm["alias"], "cohort": arm["cohort"],
                    "input_sha256": arm["input_sha256"],
                    "seconds": 1.0, "peak_rss": 1_000_000,
                    "runner_receipt_sha256": "c" * 64}
        return runner

    def handoff_all(self, registry):
        for tool in TOOLS:
            sup.make_handoff(self.px, registry, tool)

    def test_supervisor_cannot_start_unarmed(self):
        calls = []
        with self.assertRaisesRegex(sup.HandoffRequired, "inert"):
            self.supervisor(self.fake_runner(calls)).start()
        self.assertEqual(calls, [])

    def test_supervisor_cannot_start_without_verified_handoff(self):
        calls = []
        with self.assertRaisesRegex(sup.HandoffRequired, "handoff"):
            self.supervisor(self.fake_runner(calls)).start(armed=True)
        self.assertEqual(calls, [])

    def test_unpinned_tool_cannot_be_handed_off(self):
        data = json.loads(REGISTRY.read_text())
        registry = write_json(self.root / "raw.json", data)
        with self.assertRaisesRegex(sup.HandoffRequired, "proof"):
            sup.make_handoff(self.px, registry, "skesa")

    def test_image_receipt_alone_cannot_assert_tests_passed(self):
        registry = self.registry()
        data = json.loads(registry.read_text())
        item = next(x for x in data["candidates"] if x["id"] == "skesa")
        item.pop("pilot_evidence")
        item["status"] = "image-pinned"
        image_only = write_json(self.root / "image-only.json", data)
        with self.assertRaisesRegex(sup.HandoffRequired, "two-cohort pilot"):
            sup.make_handoff(self.px, image_only, "skesa")

    def test_tampered_handoff_never_enables_execution(self):
        calls = []
        registry = self.registry()
        self.handoff_all(registry)
        path = sup.handoff_path(self.px, "skesa")
        record = json.loads(path.read_text())
        record["agent"] = "someone-else"
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(sup.HandoffRequired, "handoff"):
            self.supervisor(self.fake_runner(calls), registry).start(armed=True)
        self.assertEqual(calls, [])

    def test_resume_skips_terminal_receipts_and_balances_tools(self):
        registry = self.registry()
        self.handoff_all(registry)
        calls = []
        first = self.supervisor(self.fake_runner(calls, stop_after=2),
                                registry).start(armed=True)
        self.assertEqual(first["completed"], [
            "skesa-physical-PX-R001", "minia-physical-PX-R001"])
        self.assertEqual(first["status"], "stopped")
        (self.px / sup.STOP_FILE).unlink()
        second = self.supervisor(self.fake_runner(calls, stop_after=2),
                                 registry).start(armed=True)
        self.assertEqual(second["completed"][:2], [
            "skesa-physical-PX-R002", "minia-physical-PX-R002"])
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[:4], [
            "skesa-physical-PX-R001", "minia-physical-PX-R001",
            "skesa-physical-PX-R002", "minia-physical-PX-R002"])

    def test_retry_resume_reuses_only_empty_canonical_output(self):
        registry = self.registry()
        self.handoff_all(registry)
        plan = sched.build_plan(registry, self.source(), self.px)
        arm = next(iter(sup.balanced_pending(plan, sched.resume(plan, self.px))))
        original = sched.record_outcome(
            self.px, arm, None, "failure", failure_reason="identity_lost",
            runner_receipt_sha256="b" * 64)
        output = self.px / "outputs" / (arm["tool_id"] + "-" + arm["alias"])
        archive = output.parent / "attempts" / (output.name + ".attempt-001")
        archive.mkdir(parents=True)
        (archive / "original.log").write_bytes(b"original failure evidence")
        output.mkdir()
        calls = []
        result = self.supervisor(self.fake_runner(calls, stop_after=1),
                                 registry).start(armed=True)
        self.assertEqual(calls, [sched.receipt_id(arm)])
        self.assertEqual(result["completed"], calls)
        self.assertEqual(sched.verify_receipt(self.px, arm)["attempt"], 2)
        self.assertEqual(json.loads(sched.attempt_path(
            self.px, arm, 1).read_bytes()), original)
        self.assertEqual((archive / "original.log").read_bytes(),
                         b"original failure evidence")

    def test_retry_resume_refuses_nonempty_or_symlink_conflict(self):
        arm = {"tool_id": "skesa", "alias": "PX-R001"}
        output = self.px / "outputs" / "skesa-PX-R001"
        archive = output.parent / "attempts" / (output.name + ".attempt-001")
        archive.mkdir(parents=True)
        (archive / "original.log").write_bytes(b"original")
        output.mkdir()
        (output / "partial.log").write_bytes(b"partial retry")
        supervisor = self.supervisor(self.fake_runner([]))
        with self.assertRaisesRegex(ValueError, "already preserved"):
            supervisor._preserve_attempt(arm, 1)
        self.assertEqual((output / "partial.log").read_bytes(), b"partial retry")
        self.assertEqual((archive / "original.log").read_bytes(), b"original")
        (output / "partial.log").unlink()
        output.rmdir()
        output.symlink_to(archive, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            supervisor._preserve_attempt(arm, 1)
        self.assertEqual((archive / "original.log").read_bytes(), b"original")

    def test_balanced_dispatch_catches_up_and_preserves_plan_digest(self):
        registry = self.registry()
        plan = sched.build_plan(registry, self.source(), self.px)
        # SKESA is 120 arms ahead of Minia, like the live PX campaign.
        for arm in plan["pending"][:120]:
            self.assertEqual(arm["tool_id"], "skesa")
            sched.record_outcome(self.px, arm, self.out, "success",
                                 seconds=1.0, peak_rss=100,
                                 runner_receipt_sha256="c" * 64)
        plan = sched.build_plan(registry, self.source(), self.px)
        digest = sched._plan_digest(plan)
        pending = sched.resume(plan, self.px)
        ordered = list(sup.balanced_pending(plan, pending))
        self.assertEqual(ordered[:120],
                         [a for a in pending if a["tool_id"] == "minia"
                          and a["cohort"] == "physical"][:120])
        self.assertEqual([sched.receipt_id(a) for a in ordered[120:124]], [
            "skesa-physical-PX-R121", "minia-physical-PX-R121",
            "skesa-physical-PX-R122", "minia-physical-PX-R122"])
        self.assertEqual(len(ordered), len(pending))
        self.assertEqual({sched.receipt_id(a) for a in ordered},
                         {sched.receipt_id(a) for a in pending})
        physical = 2 * sched.PHYSICAL_COUNT - 120
        self.assertTrue(all(a["cohort"] == "physical"
                            for a in ordered[:physical]))
        self.assertTrue(all(a["cohort"] == "synthetic"
                            for a in ordered[physical:]))
        self.assertEqual(sched._plan_digest(plan), digest)

    def test_admission_stop_prevents_any_dispatch(self):
        registry = self.registry()
        self.handoff_all(registry)
        calls = []
        with (patch.object(sched, "admit_arm",
                           side_effect=ValueError("disk budget exceeded")),
              self.assertRaisesRegex(ValueError, "disk budget")):
            self.supervisor(self.fake_runner(calls), registry).start(armed=True)
        self.assertEqual(calls, [])
        self.assertEqual(list((self.px / "receipts").glob("*.json")), [])

    def test_stop_file_halts_without_touching_an_arm(self):
        registry = self.registry()
        self.handoff_all(registry)
        (self.px / sup.STOP_FILE).write_text("stop\n")
        calls = []
        result = self.supervisor(self.fake_runner(calls), registry).start(armed=True)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(calls, [])

    def _remap_registry(self):
        value = {
            "schema": remap_diagnostic.REGISTRY_SCHEMA,
            "tool_id": remap_diagnostic.TOOL_ID,
            "label": remap_diagnostic.LABEL,
            "method_kind": remap_diagnostic.METHOD_KIND,
            "de_novo": False,
            "invocation": "micall analyze sample /reads/R1.fastq.gz /reads/R2.fastq.gz /results --all_projects",
            "image": {"sha256": self.base_image_id,
                      "reuse": "frozen-clinical-base"},
            "source_commit": "a" * 40, "frozen_master_commit": "a" * 40,
            "reference_panel_sha256": "c" * 64,
            "inputs": {"real": "d" * 64, "synthetic": "e" * 64},
            "guard": {"max_wall_seconds": 2400, "max_rss_bytes": 4_000_000_000,
                      "cpu_allocation": 2, "exclusive_execution_slot": True,
                      "kernel_enforcement": False,
                      "minimum_free_bytes": 32 * 1024 ** 3},
            "base_contract": dict(self.base_contract),
            "acceptance_effect": "none", "enabled": True}
        (self.px / sup.sched.REMAP_REGISTRY_NAME).write_text(
            json.dumps(value, sort_keys=True))

    def test_remap_arm_is_dispatched_before_ordinary_px(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        calls, remap_calls = [], []

        def remap_runner(arm, case, *, reserve_bytes):
            remap_calls.append(sup.sched.receipt_id(arm))
            (self.px / sup.STOP_FILE).write_text("stop\n")
            return {"outcome": "success"}

        supervisor = sup.BackgroundSupervisor(
            registry, self.baseline(), self.source(), self.px,
            self.fake_runner(calls, stop_after=1), remap_runner=remap_runner)
        result = supervisor.start(armed=True)
        self.assertEqual(remap_calls, ["micall-remap-physical-R001"])
        self.assertEqual(calls, [])
        self.assertEqual(result["status"], "stopped")
        self.assertFalse((self.px / "receipts"
                          / "micall-remap-physical-R001.json").exists())

    def test_remap_deferred_then_ordinary_backfill_runs(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        calls, remap_calls = [], []

        def remap_runner(arm, case, *, reserve_bytes):
            remap_calls.append(sup.sched.receipt_id(arm))
            return {"outcome": "deferred", "blockers": ["grant_absent"]}

        def diagnostics(root, arm, case, receipt):
            sched.verify_receipt(root, arm)

        supervisor = sup.BackgroundSupervisor(
            registry, self.baseline(), self.source(), self.px,
            self.fake_runner(calls, stop_after=1), remap_runner=remap_runner,
            diagnostics=diagnostics)
        result = supervisor.start(armed=True)
        self.assertEqual(remap_calls, ["micall-remap-physical-R001"])
        self.assertEqual(len(calls), 1)
        self.assertIn("skesa-physical-PX-R001", result["completed"])
        self.assertNotIn("micall-remap-physical-R001", result["completed"])

    def test_missing_remap_runner_falls_back_to_ordinary(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        calls = []

        def diagnostics(root, arm, case, receipt):
            sched.verify_receipt(root, arm)

        supervisor = sup.BackgroundSupervisor(
            registry, self.baseline(), self.source(), self.px,
            self.fake_runner(calls, stop_after=1), diagnostics=diagnostics)
        result = supervisor.start(armed=True)
        self.assertEqual(len(calls), 1)
        self.assertIn("skesa-physical-PX-R001", result["completed"])
        self.assertNotIn("micall-remap-physical-R001", result["completed"])

    def test_remap_reconsidered_at_every_arm_boundary(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        events = []

        def diagnostics(root, arm, case, receipt):
            sched.verify_receipt(root, arm)

        def remap_runner(arm, case, *, reserve_bytes):
            alias = arm["alias"]
            events.append("remap:" + alias)
            if (alias == "R001"
                    and len([e for e in events if e.startswith("remap:")]) == 1):
                # Grant arrives mid-run: the same alias is retried and succeeds.
                return {"outcome": "deferred", "blockers": ["grant_absent"]}
            events.append("remap_complete:" + alias)
            return {"outcome": "success"}

        def ordinary(arm, case, *, reserve_bytes):
            events.append("px:" + arm["alias"])
            if len([e for e in events if e.startswith("px:")]) >= 3:
                (self.px / sup.STOP_FILE).write_text("test\n")
            return {"outcome": "success", "output_path": self.out,
                    "alias": arm["alias"], "cohort": arm["cohort"],
                    "input_sha256": arm["input_sha256"],
                    "seconds": 1.0, "peak_rss": 1000,
                    "runner_receipt_sha256": "c" * 64}

        supervisor = sup.BackgroundSupervisor(
            registry, self.baseline(), self.source(), self.px, ordinary,
            remap_runner=remap_runner, diagnostics=diagnostics)
        supervisor.start(armed=True)
        self.assertEqual(events[:4], [
            "remap:R001", "px:PX-R001", "remap:R001", "remap_complete:R001"])
        self.assertEqual(len([e for e in events if e.startswith("px:")]), 3)

    def test_balanced_no_feedback_is_finite_and_cohort_ordered(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        plan = sched.build_plan(registry, self.source(), self.px)
        ordered = list(sup.balanced_pending(plan, sched.resume(plan, self.px)))
        self.assertEqual(ordered[0]["tool_id"], sched.REMAP_TOOL_ID)
        self.assertEqual(sum(a["tool_id"] == sched.REMAP_TOOL_ID
                             for a in ordered), 198)
        ordinary = [a for a in ordered if a["tool_id"] != sched.REMAP_TOOL_ID]
        # Original per-cohort balance: two tools alternate on the same alias
        # before advancing, and all 396 physical arms precede any synthetic.
        self.assertEqual([a["alias"] for a in ordinary[:4]],
                         ["PX-R001", "PX-R001", "PX-R002", "PX-R002"])
        self.assertTrue(all(a["cohort"] == "physical"
                            for a in ordinary[:396]))
        self.assertTrue(all(a["cohort"] == "synthetic"
                            for a in ordinary[396:]))
        self.assertEqual(ordinary[396]["alias"], "PX-H001")

    def test_deferred_remap_alias_retried_after_one_ordinary(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        plan = sched.build_plan(registry, self.source(), self.px)
        pending = sup._Pending(sched.resume(plan, self.px))
        pending.remap_state = {}
        generator = sup.balanced_pending(plan, pending)
        remap = next(generator)
        self.assertEqual(remap["alias"], "R001")
        pending.remap_state["feedback"] = (remap, "deferred")
        ordinary = next(generator)
        self.assertEqual(ordinary["tool_id"], "skesa")
        self.assertEqual(ordinary["cohort"], "physical")
        retry = next(generator)
        self.assertEqual((retry["tool_id"], retry["alias"]),
                         (sched.REMAP_TOOL_ID, "R001"))

    def test_terminal_remap_alias_never_redelivered(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        plan = sched.build_plan(registry, self.source(), self.px)
        pending = sup._Pending(sched.resume(plan, self.px))
        pending.remap_state = {}
        generator = sup.balanced_pending(plan, pending)
        remap = next(generator)
        pending.remap_state["feedback"] = (remap, "success")
        rest = list(generator)
        self.assertFalse(any(a["tool_id"] == sched.REMAP_TOOL_ID
                             and a["alias"] == "R001" for a in rest))

    def test_successful_remap_stays_ahead_of_ordinary(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        events = []

        def diagnostics(root, arm, case, receipt):
            sched.verify_receipt(root, arm)

        def remap_runner(arm, case, *, reserve_bytes):
            events.append(arm["alias"])
            if len(events) == 3:
                (self.px / sup.STOP_FILE).write_text("test\n")
            return {"outcome": "success"}

        def ordinary(arm, case, *, reserve_bytes):
            self.fail("ordinary PX must not run before successful remap arms")

        supervisor = sup.BackgroundSupervisor(
            registry, self.baseline(), self.source(), self.px, ordinary,
            remap_runner=remap_runner, diagnostics=diagnostics)
        supervisor.start(armed=True)
        self.assertEqual(events, ["R001", "R002", "R003"])

    def test_newly_granted_alias_retried_on_next_start(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        calls = []

        def diagnostics(root, arm, case, receipt):
            sched.verify_receipt(root, arm)

        def remap_runner(arm, case, *, reserve_bytes):
            calls.append("remap")
            return ({"outcome": "success"} if len(calls) > 1
                    else {"outcome": "deferred", "blockers": ["grant_absent"]})

        def ordinary(arm, case, *, reserve_bytes):
            (self.px / sup.STOP_FILE).write_text("test\n")
            return {"outcome": "success", "output_path": self.out,
                    "alias": arm["alias"], "cohort": arm["cohort"],
                    "input_sha256": arm["input_sha256"],
                    "seconds": 1.0, "peak_rss": 1000,
                    "runner_receipt_sha256": "c" * 64}

        supervisor = sup.BackgroundSupervisor(
            registry, self.baseline(), self.source(), self.px, ordinary,
            remap_runner=remap_runner, diagnostics=diagnostics)
        first = supervisor.start(armed=True)
        self.assertNotIn("micall-remap-physical-R001", first["completed"])
        (self.px / sup.STOP_FILE).unlink()
        second = supervisor.start(armed=True)
        self.assertIn("micall-remap-physical-R001", second["completed"])

    def test_generic_p1_stop_prevents_remap_and_ordinary(self):
        registry = self.registry()
        self.handoff_all(registry)
        self._remap_registry()
        (self.px / sup.STOP_FILE).write_text("p1-owner\n")
        calls, remap_calls = [], []

        def remap_runner(arm, case, *, reserve_bytes):
            remap_calls.append("called")
            return {"outcome": "success"}

        supervisor = sup.BackgroundSupervisor(
            registry, self.baseline(), self.source(), self.px,
            self.fake_runner(calls), remap_runner=remap_runner)
        result = supervisor.start(armed=True)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(calls, [])
        self.assertEqual(remap_calls, [])
        self.assertEqual(result["completed"], [])

    def test_stop_armed_during_admission_prevents_dispatch_and_resumes(self):
        """A drain inside admission must not dispatch or complete an arm."""
        registry = self.registry()
        self.handoff_all(registry)
        calls = []
        real_admit = sched.admit_arm

        def admit_then_stop(*args, **kwargs):
            result = real_admit(*args, **kwargs)
            (self.px / sup.STOP_FILE).write_text("stop\n")
            return result

        with patch.object(sched, "admit_arm", side_effect=admit_then_stop):
            result = self.supervisor(self.fake_runner(calls), registry).start(
                armed=True)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["completed"], [])
        self.assertEqual(calls, [])
        self.assertEqual(list((self.px / "receipts").glob("*.json")), [])

        # Owner retires STOP; the untouched arm resumes and completes once.
        (self.px / sup.STOP_FILE).unlink()
        resumed = self.supervisor(self.fake_runner(calls, stop_after=1),
                                  registry).start(armed=True)
        self.assertEqual(len(calls), 1)
        self.assertEqual(resumed["completed"], calls)

    def test_stop_during_authorized_retry_admission_consumes_nothing(self):
        """No claim, runner or completion when STOP arrives before attempt 3.

        The entire test stays hermetic: guard identity is injected from the
        pinned fixture for authorization, resume and receipt recording too, so
        no host deployment/control root is consulted.
        """
        registry = self.registry()
        self.handoff_all(registry)
        plan = sched.build_plan(registry, self.source(), self.px)
        arm = next(iter(sup.balanced_pending(plan, sched.resume(plan, self.px))))
        arm_id = sched.receipt_id(arm)
        for _ in range(sched.MAX_INFRA_ATTEMPTS):
            sched.record_outcome(self.px, arm, None, "failure",
                                 failure_reason="measurement_unavailable",
                                 runner_receipt_sha256="b" * 64)
        guard_modules = json.loads(
            (GUARD_FIXTURE / guard_source.IDENTITY_NAME).read_bytes())["sources"]
        calls, claims = [], []
        real_admit = sched.admit_arm

        def admit_then_stop(*args, **kwargs):
            result = real_admit(*args, **kwargs)
            (self.px / sup.STOP_FILE).write_text("stop\n")
            return result

        def spy_claim(root_arg, arm_arg):
            claims.append(sched.receipt_id(arm_arg))

        with patch.object(guard_source, "verify", return_value=guard_modules):
            authz.authorize(self.px, arm)
            self.assertIsNotNone(authz.verify(self.px, arm))
            with (patch.object(sched, "admit_arm", side_effect=admit_then_stop),
                  patch.object(authz, "claim", side_effect=spy_claim)):
                result = self.supervisor(self.fake_runner(calls), registry).start(
                    armed=True)
            self.assertEqual(result["status"], "stopped")
            self.assertEqual(result["completed"], [])
            self.assertEqual(calls, [])
            self.assertEqual(claims, [])
            self.assertIsNotNone(authz.verify(self.px, arm))
            self.assertEqual(sched.verify_receipt(self.px, arm)["attempt"],
                             sched.MAX_INFRA_ATTEMPTS)

            (self.px / sup.STOP_FILE).unlink()
            resumed = self.supervisor(self.fake_runner(calls, stop_after=1),
                                      registry).start(armed=True)
            self.assertEqual(calls, [arm_id])
            self.assertEqual(resumed["completed"], [arm_id])
            receipt = sched.verify_receipt(self.px, arm)
            self.assertEqual(receipt["attempt"], sched.AUTHORIZED_EXTRA_ATTEMPT)
            self.assertEqual(receipt["outcome"], "success")

    def test_inner_stop_is_remembered_if_owner_retires_sentinel(self):
        """No later arm runs when the owner removes STOP during the return."""
        registry = self.registry()
        self.handoff_all(registry)
        calls = []
        supervisor = self.supervisor(self.fake_runner(calls), registry)
        plan = sched.build_plan(registry, supervisor.source, self.px)
        expected_remaining = len(sched.resume(plan, self.px))
        stop_path = self.px / sup.STOP_FILE
        real_admit = sched.admit_arm

        def admit_then_stop(*args, **kwargs):
            result = real_admit(*args, **kwargs)
            stop_path.write_text("stop\n")
            return result

        seen = {"n": 0}

        def stopped_then_retired():
            seen["n"] += 1
            if seen["n"] == 2 and stop_path.is_file():
                stop_path.unlink()  # owner retires before start() sees return
                return True
            return stop_path.is_file()

        with (patch.object(sched, "admit_arm", side_effect=admit_then_stop),
              patch.object(supervisor, "_stopped",
                           side_effect=stopped_then_retired)):
            result = supervisor.start(armed=True)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["completed"], [])
        self.assertEqual(result["remaining"], expected_remaining)
        self.assertEqual(calls, [])
        self.assertFalse(stop_path.exists())

    def test_runner_type_error_after_side_effect_is_never_replayed(self):
        calls = []

        def runner(arm, case, *, reserve_bytes=None):
            calls.append(reserve_bytes)
            raise TypeError("guarded runner internal failure")

        supervisor = self.supervisor(runner)
        with self.assertRaisesRegex(TypeError, "guarded runner internal failure"):
            supervisor._run_runner({}, None, 3 * 1024**3)
        self.assertEqual(calls, [3 * 1024**3])

    def test_runner_without_reservation_keyword_is_rejected_without_execution(self):
        calls = []

        def runner(arm, case):
            calls.append((arm, case))

        supervisor = self.supervisor(runner)
        with self.assertRaises(TypeError):
            supervisor._run_runner({}, None, 3 * 1024**3)
        self.assertEqual(calls, [])

    def test_unclassified_runner_failure_is_rejected(self):
        registry = self.registry()
        self.handoff_all(registry)
        calls = []

        def bad(arm, case, *, reserve_bytes):
            calls.append(1)
            return {"outcome": "failure", "failure_reason": "spurious",
                    "alias": arm["alias"], "cohort": arm["cohort"],
                    "input_sha256": arm["input_sha256"]}

        with self.assertRaisesRegex(ValueError, "not classified"):
            self.supervisor(bad, registry).start(armed=True)
        self.assertEqual(list((self.px / "receipts").glob("*.json")), [])

    def test_report_from_another_canonical_alias_is_rejected(self):
        registry = self.registry()
        self.handoff_all(registry)

        def wrong_alias(arm, case, *, reserve_bytes):
            return {"outcome": "success", "output_path": self.out,
                    "alias": "PX-R053", "cohort": arm["cohort"],
                    "input_sha256": arm["input_sha256"], "seconds": 1.0}

        with self.assertRaisesRegex(ValueError, "does not match dispatched case"):
            self.supervisor(wrong_alias, registry).start(armed=True)
        self.assertEqual(list((self.px / "receipts").glob("*.json")), [])

    def test_no_private_identity_reaches_receipts_or_checkpoint(self):
        registry = self.registry()
        self.handoff_all(registry)
        calls = []
        self.supervisor(self.fake_runner(calls, stop_after=1), registry).start(armed=True)
        for path in list((self.px / "receipts").glob("*.json")) + [
                sched.checkpoint_path(self.px)]:
            text = path.read_text()
            self.assertNotIn(".fastq", text)
            self.assertNotIn("secret", text)
            self.assertNotIn("/workspace", text)


if __name__ == "__main__":
    unittest.main()


class FakeProbes:
    def __init__(self, *, stop_armed=True):
        self.stop_armed = stop_armed

    def disk_free(self, path, *, reserve_bytes=None):
        return 100 * 1024 ** 3

    def lock_free(self, path):
        return True

    def stop(self, path):
        return {"armed": self.stop_armed,
                "owner": OPERATOR if self.stop_armed else None}

    def watchdog(self, path, graphroot, snapshot=None):
        return {"ready": True}


def case_input(case):
    return case.input_hashes()


class RemapDispatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.guard = self.root / "guard"
        self.guard.mkdir()
        graphroot = self.root / "store"
        runroot = self.root / "runroot"
        graphroot.mkdir()
        runroot.mkdir()
        self.storage_conf = self.root / "storage.conf"
        self.storage_conf.write_text(
            '[storage]\ngraphroot = "%s"\nrunroot = "%s"\n' % (graphroot, runroot))
        self.config = dataclasses.replace(
            cli.ReadinessConfig(), guard_root=self.guard,
            watchdog_path=self.guard / ".watchdog-alive.json",
            storage_conf=self.storage_conf,
            lock_path=self.root / ".global-worker.lock",
            stop_path=self.root / ".remap-pilot.STOP",
            manifest_path=self.root / "readback.json",
            manifest_sha256="a" * 64)
        now = time.time()
        self.alive = {"schema": heartbeat.ALIVE_SCHEMA, "at_utc": now,
                      "pid": 4242, "fingerprint": [12345, 4026532737],
                      "graphroot": str(graphroot)}
        (self.guard / ".watchdog-alive.json").write_text(json.dumps(self.alive))
        self.r1 = self.root / "R1.fastq.gz"
        self.r2 = self.root / "R2.fastq.gz"
        self.r1.write_bytes(b"@r1\nACGT\n+\n!!!!\n")
        self.r2.write_bytes(b"@r2\nTGCA\n+\n!!!!\n")
        self.hashes = {"R1": hashlib.sha256(self.r1.read_bytes()).hexdigest(),
                       "R2": hashlib.sha256(self.r2.read_bytes()).hexdigest()}
        self.panel = self.root / "panel.json"
        self.panel.write_bytes(b"fake-posthoc-panel")
        self.grant_path = self.root / "remap-grant.json"
        self.grant = {"schema": dispatch.GRANT_SCHEMA,
                      "issue": cli.ISSUE_ID, "operator": OPERATOR,
                      "aliases": ["R001"], "cohorts": ["physical", "synthetic"],
                      "panel_path": str(self.panel),
                      "panel_sha256": remap_runner.PANEL_SHA256,
                      "expires_at_utc": time.time() + 3600,
                      "acceptance_effect": "none"}
        self.grant_path.write_text(json.dumps(self.grant))
        self.arm = {"tool_id": sched.REMAP_TOOL_ID, "cohort": "physical",
                    "alias": "R001", "input_sha256": dict(self.hashes),
                    "manifest_sha256": "d" * 64,
                    "image_sha256": "b" * 64,
                    "image_digest": "sha256:" + "d" * 64,
                    "source_commit": remap_runner.SOURCE_COMMIT}
        self.case = SimpleNamespace(
            alias="R001", cohort="physical", r1=self.r1, r2=self.r2,
            input_hashes=lambda: dict(self.hashes))

    def _patches(self, admitted=True):
        """Fake only the host probes and the guarded subprocess boundary."""
        def readiness(*, alias, reads_dir, attempt_dir, cidfile, stamp, token,
                      config=None, probes=None, snapshot=None):
            reads = sorted(Path(reads_dir).iterdir())
            hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest()
                      for name, path in zip(("R1", "R2"), reads)
                      if path.is_file()}
            plan = {
                "schema": remap_runner.PLAN_SCHEMA, "tool_id": remap_runner.TOOL_ID,
                "label": remap_runner.LABEL, "method_kind": remap_runner.METHOD_KIND,
                "de_novo": False, "executed": False,
                "qualification_claim": "NONE",
                "run_id": ("remap-" + ("synthetic" if alias.startswith("H")
                                       else "real")
                           + f"-{stamp.lower()}-{token}"),
                "cohort": ("synthetic" if alias.startswith("H") else "real"),
                "alias": alias,
                "attempt_id": f"remap-{alias}-{stamp}-{token}",
                "argv": ["micall", "analyze", "sample", "--all_projects"],
                "argv_sha256": "b" * 64,
                "guard": dict(remap_runner.GUARD),
                "source": {"commit": remap_runner.SOURCE_COMMIT,
                           "tree": remap_runner.SOURCE_TREE,
                           "sample_py_sha256": remap_runner.SAMPLE_PY_SHA256,
                           "projects_json_sha256": remap_runner.PROJECTS_JSON_SHA256},
                "image": {"id": "b" * 64,
                          "digest": "sha256:" + "d" * 64,
                          "reuse": "frozen-clinical-base", "rebuilt": False},
                "reference": {"panel_sha256": remap_runner.PANEL_SHA256,
                              "panel_role": "post_hoc_scoring_panel_only_never_mounted",
                              "reconstruction_assets": "packaged-projects.json-in-frozen-base",
                              "reconstruction_assets_sha256": remap_runner.PROJECTS_JSON_SHA256,
                              "truth_mounted": False,
                              "synthetic_truth_mounted": False,
                              "scoring_panel_mounted": False},
                "inputs": {"canonical_manifest_sha256": "d" * 64,
                           "paired_input_sha256": "c" * 64,
                           "read_sha256": hashes,
                           "read_basenames": [p.name for p in reads],
                           "read_mount_entries": [p.name for p in reads]},
                "outputs": {"unstitched_contigs": "not-applicable"}}
            if not admitted:
                return {"admitted": False, "blockers": ["stop_not_armed"],
                        "plan": plan, "inputs": {}, "shared_guard": {}}
            return {"admitted": True, "blockers": [], "plan": plan,
                    "preflight": {"admitted": True, "reasons": []},
                    "inputs": {"cohort": ("synthetic" if alias.startswith("H")
                                          else "real"), "read_sha256": hashes,
                               "read_basenames": [p.name for p in reads]},
                    "shared_guard": {"stop": {"armed": True,
                                              "owner": OPERATOR}}}

        def checker(path, *, config, graphroot, snapshot=None, clock=None):
            def verify():
                record = json.loads(Path(path).read_bytes())
                if record.get("schema") != cli.WATCHDOG_CHECKER_SCHEMA:
                    raise ValueError("fake_checker_schema")
                return record
            return verify

        calls = []

        def execute(pilot_case, *, plan, preflight_result, output_dir,
                    attempt_dir, operator_owner, stop_path, watchdog_ready,
                    guard_root):
            # Stand-in for the guarded subprocess: validate the freshly
            # generated, case-bound gate records before allowing execution.
            token = plan["run_id"].split("-", 3)[3]
            cli._load_authorization(
                Path(attempt_dir) / "authorization.json",
                operator=operator_owner, alias=plan["alias"],
                run_id=plan["run_id"], token=token,
                graphroot=str(self.root / "store"))
            watchdog_ready()
            calls.append(plan["alias"])
            receipt = remap_runner.build_receipt(
                plan, status="failed", failure_reason="fake_subprocess_exit")
            ctl.retain_case_artifacts(attempt_dir=Path(attempt_dir),
                                      receipt=receipt)
            return receipt

        return (
            patch.object(cli, "build_readiness_report", side_effect=readiness),
            patch.object(cli, "_watchdog_checker", side_effect=checker),
            patch.object(cli, "digest_file",
                         return_value=remap_runner.PANEL_SHA256),
            (calls, execute))

    def test_fresh_gates_and_immutable_receipt_are_produced(self):
        patches = self._patches(admitted=True)
        with patches[0], patches[1], patches[2]:
            dispatcher = dispatch.RemapDispatch(
                self.root, grant_path=self.grant_path, config=self.config,
                probes=FakeProbes())
            # Inject the fake guarded subprocess at the controller boundary.
            dispatcher.execute = patches[3][1]
            report = dispatcher(self.arm, self.case)

        self.assertEqual(report["outcome"], "failure")
        self.assertEqual(report["failure_reason"], "fake_subprocess_exit")
        self.assertEqual(patches[3][0], ["R001"])
        receipt = sched.verify_remap_receipt(self.root, self.arm)
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt["status"], "failed")
        self.assertFalse((self.root / "receipts" / "micall-remap-physical-R001.json").exists())

    def test_synthetic_remap_uses_grant_truth_pins(self):
        truth_fasta = self.root / "hidden-truth.fasta"
        truth_fasta.write_bytes(b">t1\nACGT\n")
        # cli.digest_file is faked by _patches for the pinned panel; use that
        # same pinned digest for the grant's truth pin in this hermetic test.
        truth_sha = remap_runner.PANEL_SHA256
        truth_manifest = self.root / "synthetic-truth.json"
        truth_manifest.write_text(json.dumps(
            {"sha256": {"hidden-truth/haplotypes.fasta": truth_sha}}))
        grant = dict(self.grant, aliases=["H001"], cohorts=["synthetic"])
        self.grant_path.write_text(json.dumps(grant))
        arm = dict(self.arm, alias="H001", cohort="synthetic",
                   truth_manifest=str(truth_manifest),
                   truth_fasta=str(truth_fasta), truth_sha256=truth_sha)
        patches = self._patches(admitted=True)
        with patches[0], patches[1], patches[2]:
            dispatcher = dispatch.RemapDispatch(
                self.root, grant_path=self.grant_path, config=self.config,
                probes=FakeProbes())
            dispatcher.execute = patches[3][1]
            report = dispatcher(arm, self.case)
        self.assertEqual(report["outcome"], "failure")
        self.assertEqual(report["alias"], "H001")
        self.assertEqual(patches[3][0], ["H001"])
        self.assertIsNotNone(sched.verify_remap_receipt(self.root, arm))

    def test_grant_expiry_bounds_fresh_case_authorization(self):
        patches = self._patches(admitted=True)
        with patches[0], patches[1], patches[2]:
            expires = time.time() + 120
            self.grant_path.write_text(json.dumps(
                dict(self.grant, expires_at_utc=expires)))
            dispatcher = dispatch.RemapDispatch(
                self.root, grant_path=self.grant_path, config=self.config,
                probes=FakeProbes(), ttl_seconds=600)
            operator, panel, grant_expiry = dispatcher._grant("R001")
            _, auth_path, _ = dispatcher._gate_files(
                operator=operator, alias="R001", run_id="remap-real-test-token",
                token="token", grant_expires=grant_expiry)
            auth = json.loads(auth_path.read_text())
            self.assertEqual(grant_expiry, expires)
            self.assertLessEqual(auth["expires_at_utc"], expires)
            self.assertGreater(auth["expires_at_utc"], time.time())

    def test_old_ivanka_image_arm_is_deferred_without_dispatch(self):
        patches = self._patches(admitted=True)
        with patches[0], patches[1], patches[2]:
            dispatcher = dispatch.RemapDispatch(
                self.root, grant_path=self.grant_path, config=self.config,
                probes=FakeProbes())
            dispatcher.execute = patches[3][1]
            report = dispatcher(dict(self.arm, image_sha256=(
                sched.REMAP_OLD_IMAGE_ID)), self.case)
        self.assertEqual(report["outcome"], "deferred")
        self.assertEqual(report["blockers"], ["old_ivanka_image_forbidden"])
        self.assertEqual(patches[3][0], [])

    def test_expired_grant_defers_without_dispatch(self):
        patches = self._patches(admitted=True)
        with patches[0], patches[1], patches[2]:
            self.grant_path.write_text(json.dumps(
                dict(self.grant, expires_at_utc=time.time() - 1)))
            dispatcher = dispatch.RemapDispatch(
                self.root, grant_path=self.grant_path, config=self.config,
                probes=FakeProbes())
            dispatcher.execute = patches[3][1]
            report = dispatcher(self.arm, self.case)
        self.assertEqual(report["outcome"], "deferred")
        self.assertIn("grant_ValueError", report["blockers"])
        self.assertEqual(patches[3][0], [])

    def test_distinct_synthetic_arms_use_distinct_truth_pins(self):
        seen = {}
        base_patches = self._patches(admitted=True)
        original_execute = base_patches[3][1]

        def recording_execute(pilot_case, **kwargs):
            seen[pilot_case.alias] = pilot_case.truth_fasta
            return original_execute(pilot_case, **kwargs)

        with base_patches[0], base_patches[1]:
            with patch.object(cli, "digest_file",
                              side_effect=lambda p: (
                                  remap_runner.PANEL_SHA256
                                  if Path(p).name == "panel.json"
                                  else hashlib.sha256(Path(p).read_bytes()).hexdigest())):
                self.grant_path.write_text(json.dumps(dict(
                    self.grant, aliases=["H001", "H002"],
                    cohorts=["synthetic"])))
                dispatcher = dispatch.RemapDispatch(
                    self.root, grant_path=self.grant_path, config=self.config,
                    probes=FakeProbes(), execute=recording_execute)
                for alias, content in (("H001", b">t1\nACGT\n"),
                                       ("H002", b">t2\nTTTT\n")):
                    fasta = self.root / f"{alias}-truth.fasta"
                    fasta.write_bytes(content)
                    truth_sha = hashlib.sha256(content).hexdigest()
                    manifest = self.root / f"{alias}-truth.json"
                    manifest.write_text(json.dumps(
                        {"sha256": {"hidden-truth/haplotypes.fasta": truth_sha}}))
                    arm = dict(self.arm, alias=alias, cohort="synthetic",
                               truth_manifest=str(manifest),
                               truth_fasta=str(fasta), truth_sha256=truth_sha)
                    report = dispatcher(arm, self.case)
                    self.assertEqual(report["alias"], alias)
        self.assertEqual(seen["H001"].endswith("H001-truth.fasta"), True)
        self.assertEqual(seen["H002"].endswith("H002-truth.fasta"), True)
        self.assertNotEqual(seen["H001"], seen["H002"])

    def test_blocked_readiness_defers_without_receipt(self):
        patches = self._patches(admitted=False)
        with patches[0], patches[1], patches[2]:
            dispatcher = dispatch.RemapDispatch(
                self.root, grant_path=self.grant_path, config=self.config,
                probes=FakeProbes(stop_armed=False))
            dispatcher.execute = patches[3][1]
            report = dispatcher(self.arm, self.case)
        self.assertEqual(report["outcome"], "deferred")
        self.assertIn("remap_stop_not_armed_by_owner", report["blockers"])
        self.assertFalse(
            (self.root / sched.REMAP_RECEIPT_DIR / "R001.json").exists())
        self.assertEqual(patches[3][0], [])


class LiveCLIIntegrationTests(unittest.TestCase):
    def test_supervise_cli_wires_default_remap_dispatch(self):
        """The armed live CLI, not a caller, supplies the production adapter."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / "registry.json"
            registry.write_text("{}")
            panel = root / "panel.json"
            panel.write_text("{}")
            argv = ["px_execution", "--registry", str(registry),
                    "--root", str(root), "--supervise", "--armed",
                    "--remap-grant", str(panel)]
            captured = {}

            class FakeSupervisor:
                def __init__(self, *args, **kwargs):
                    captured.update(kwargs)

                def start(self, *, armed=False):
                    return {"status": "test"}

            sentinel_source = object()
            real_is_file, real_read_bytes, real_open = (
                Path.is_file, Path.read_bytes, Path.open)

            def guarded(method, real):
                def check(path, *args, **kwargs):
                    if "/workspace" in str(path):
                        raise AssertionError("host /workspace access in hermetic CLI test")
                    return real(path, *args, **kwargs)
                return check

            with (patch("sys.argv", argv),
                  # Patch the exact module object that main() calls, not a
                  # sibling import: load_cohort otherwise reads frozen host
                  # cohort files under /workspace.
                  patch.object(px_execution, "load_cohort",
                               return_value=sentinel_source),
                  patch.object(px_execution.exploratory_policy, "checked",
                               return_value={
                                   "storage_baseline_sha256": "a" * 64,
                                   "policy": {"dedicated_podman_storage_conf":
                                              str(root / "storage.conf")}}),
                  patch.object(px_execution, "checked_baseline",
                               return_value=root / "baseline.json"),
                  patch.object(px_execution.sup, "BackgroundSupervisor",
                               FakeSupervisor),
                  # Tripwire: any host /workspace read during main() fails.
                  patch.object(Path, "is_file",
                               guarded("is_file", real_is_file)),
                  patch.object(Path, "read_bytes",
                               guarded("read_bytes", real_read_bytes)),
                  patch.object(Path, "open", guarded("open", real_open))):
                px_execution.main()
            runner = captured.get("remap_runner")
            self.assertIsInstance(runner, dispatch.RemapDispatch)
            self.assertEqual(runner.grant_path, panel)


if __name__ == "__main__":
    unittest.main()
