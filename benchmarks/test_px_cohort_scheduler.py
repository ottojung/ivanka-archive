"""Adversarial proofs for canonical aliases and the resumable PX planner."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assembler_bench import exploratory_policy
from assembler_bench import px_cohort_scheduler as sched
from assembler_bench import remap_guarded_exec as gexec
from assembler_bench import remap_diagnostic, remap_runner

ROOT = Path(__file__).resolve().parents[1]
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


def promotion_registry(root, promotions=None):
    data = json.loads(REGISTRY.read_text())
    for tool, changes in (promotions or {}).items():
        item = next(x for x in data["candidates"] if x["id"] == tool)
        item.update(changes)
    return write_json(root / "registry.json", data)


def make_receipt(root, data, tool, kind, extra, image_sha256=None):
    item = next(x for x in data["candidates"] if x["id"] == tool)
    receipt = {"schema": "ivanka.exploratory." + kind + ".receipt.v1",
               "tool_id": tool, "source_commit": item["source_commit"],
               "adapter_commit": data["adapter_branch_commits"][tool],
               "image_sha256": image_sha256 or item["image_sha256"],
               "qualifying": False}
    receipt.update(extra)
    path = write_json(root / "receipts" / (kind + "-" + tool + ".json"), receipt)
    return {"path": str(path), "sha256": sha(path)}


def cases_for(cohort, r1, r2, ids=None):
    """Build cases whose canonical alias comes from sorted source identity."""
    if ids is None:
        ids = [f"P{i:03d}" if cohort == "physical" else f"S{i:03d}"
               for i in range(1, sched.EXPECTED_COUNTS[cohort] + 1)]
    canonical = sched.canonical_aliases(ids, cohort)
    return [sched.CasePair(sid, canonical[sid], cohort, r1, r2) for sid in ids]


class CanonicalAliasTests(unittest.TestCase):
    def test_aliases_are_one_based_original_assembler_bench_aliases(self):
        self.assertEqual(sched._alias(1, "physical"), "PX-R001")
        self.assertEqual(sched._alias(198, "physical"), "PX-R198")
        self.assertEqual(sched._alias(1, "synthetic"), "PX-H001")
        self.assertEqual(sched._alias(464, "synthetic"), "PX-H464")
        for bad, cohort in ((0, "physical"), (199, "physical"),
                            (0, "synthetic"), (465, "synthetic")):
            with (self.subTest(position=bad, cohort=cohort),
                  self.assertRaisesRegex(ValueError, "out of cohort range")):
                sched._alias(bad, cohort)

    def test_alias_follows_sorted_source_identity_not_pilot_ordinal(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        r1, r2 = root / "R1.fastq.gz", root / "R2.fastq.gz"
        r1.write_bytes(b"r1")
        r2.write_bytes(b"r2")
        ids = [f"P{i:03d}" for i in range(1, 199)]
        shuffled = ids[::2] + ids[1::2]  # P053 is nowhere near list position 53
        cases = cases_for("physical", r1, r2, shuffled)
        source = sched.CohortSource(cases, cases_for("synthetic", r1, r2))
        self.assertEqual(source.case("physical", "PX-R053").source_id, "P053")
        self.assertEqual(source.case("physical", "PX-R001").source_id, "P001")
        # Assigning the pilot ordinal alias instead of the canonical one fails.
        target = cases[1]
        cases[1] = sched.CasePair(target.source_id, "PX-R001", "physical",
                                  r1, r2)
        with self.assertRaisesRegex(ValueError, "canonical original alias"):
            sched.CohortSource(cases, cases_for("synthetic", r1, r2))

    def test_literal_original_manifest_ordering_and_sha(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        r1, r2 = root / "R1.fastq.gz", root / "R2.fastq.gz"
        r1.write_bytes(b"r1")
        r2.write_bytes(b"r2")
        ids = [f"sample-{i:03d}" for i in range(1, 199)]
        shuffled = ids[::-1]
        manifest = root / "manifest.tsv"
        manifest.write_text("sample\tkive_run_id\n" + "".join(
            f"{sample}\trun-{sample}\n" for sample in shuffled))
        pinned = sha(manifest)
        cases = cases_for("physical", r1, r2, shuffled)
        with patch.object(sched, "PHYSICAL_MANIFEST_SHA256", pinned):
            source = sched.CohortSource(
                cases, cases_for("synthetic", r1, r2), physical_manifest=manifest)
        self.assertEqual(source.case("physical", "PX-R198").source_id,
                         "sample-198")
        self.assertEqual(source.case("physical", "PX-R053").source_id,
                         "sample-053")
        with (patch.object(sched, "PHYSICAL_MANIFEST_SHA256", "0" * 64),
              self.assertRaisesRegex(ValueError, "manifest SHA256 changed")):
            sched.CohortSource(cases, cases_for("synthetic", r1, r2),
                               physical_manifest=manifest)

    def test_literal_v6_cohort_ordering_sha_and_paired_input_sha(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cohort = json.loads(sched.SYNTHETIC_COHORT.read_bytes())
        records = cohort["cases"]
        ids = [item["id"] for item in records]
        ordered = sorted(ids)
        canonical = sched.canonical_aliases(ids, "synthetic")
        self.assertEqual(canonical[ordered[191]], "PX-H192")
        expected = {item["id"]: {
            "R1": item["sha256"]["reads/R1.fastq.gz"],
            "R2": item["sha256"]["reads/R2.fastq.gz"]} for item in records}
        paths = {}
        for item in records:
            r1 = root / (item["id"] + "-R1")
            r2 = root / (item["id"] + "-R2")
            r1.write_text(expected[item["id"]]["R1"])
            r2.write_text(expected[item["id"]]["R2"])
            paths[item["id"]] = (r1, r2)
        shuffled = [item["id"] for item in reversed(records)]
        cases = [sched.CasePair(sid, canonical[sid], "synthetic", *paths[sid])
                 for sid in shuffled]
        physical_r1, physical_r2 = root / "R1.fastq.gz", root / "R2.fastq.gz"
        physical_r1.write_bytes(b"r1")
        physical_r2.write_bytes(b"r2")
        physical = cases_for("physical", physical_r1, physical_r2)
        real_sha = sha(sched.SYNTHETIC_COHORT)

        def digest(path):
            target = Path(path)
            return real_sha if target == sched.SYNTHETIC_COHORT else target.read_text()

        with patch.object(sched, "sha256_file", side_effect=digest):
            source = sched.CohortSource(
                physical, cases, synthetic_cohort=sched.SYNTHETIC_COHORT)
        self.assertEqual(source.case("synthetic", "PX-H192").source_id,
                         ordered[191])
        # Swapping two cases' paired reads while keeping their canonical aliases
        # must be rejected instead of comparing mismatched aliased inputs.
        swapped = list(cases)
        a, b = swapped[0], swapped[1]
        swapped[0] = sched.CasePair(a.source_id, a.alias, a.cohort,
                                    b.r1, b.r2)
        with (patch.object(sched, "sha256_file", side_effect=digest),
              self.assertRaisesRegex(ValueError, "input SHA mismatch")):
            sched.CohortSource(physical, swapped,
                               synthetic_cohort=sched.SYNTHETIC_COHORT)

    def test_attested_paired_input_sha_blocks_mismatched_aliases(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        r1, r2 = root / "R1.fastq.gz", root / "R2.fastq.gz"
        r1.write_bytes(b"r1")
        r2.write_bytes(b"r2")
        cases = cases_for("physical", r1, r2)
        distinct = {}
        for index in (0, 1):
            first, second = root / f"case-{index}-R1.fastq.gz", root / f"case-{index}-R2.fastq.gz"
            first.write_bytes(f"r1-{index}".encode())
            second.write_bytes(f"r2-{index}".encode())
            distinct[cases[index].source_id] = (first, second)
            cases[index] = sched.CasePair(cases[index].source_id,
                                          cases[index].alias, "physical",
                                          first, second)
        expected = {case.source_id: case.input_hashes() for case in cases}
        synthetic = cases_for("synthetic", r1, r2)
        sched.CohortSource(cases, synthetic,
                           attested_inputs={"physical": expected})
        swapped = list(cases)
        a, b = swapped[0], swapped[1]
        swapped[0] = sched.CasePair(a.source_id, a.alias, "physical",
                                    b.r1, b.r2)
        swapped[1] = sched.CasePair(b.source_id, b.alias, "physical",
                                    a.r1, a.r2)
        with self.assertRaisesRegex(ValueError, "input SHA mismatch"):
            sched.CohortSource(swapped, synthetic,
                               attested_inputs={"physical": expected})


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.px = self.root / "px"
        self.px.mkdir()
        self.r1 = self.root / "private-R1.fastq.gz"
        self.r2 = self.root / "private-R2.fastq.gz"
        self.r1.write_bytes(b"@private\nACGT\n+\n!!!!\n")
        self.r2.write_bytes(b"@private\nTGCA\n+\n!!!!\n")
        self.policy = patch.object(exploratory_policy, "PROVENANCE_ROOT", self.root)
        self.policy.start()
        self.addCleanup(self.policy.stop)
        self.base_contract, self.base_image_id = install_base_pins(
            self, self.px)

    def source(self):
        return sched.CohortSource(cases_for("physical", self.r1, self.r2),
                                  cases_for("synthetic", self.r1, self.r2))

    def promoted_registry(self, tools=TOOLS, stage="pilot"):
        data = json.loads(REGISTRY.read_text())
        promotions = {}
        for tool in tools:
            changes = {"status": stage, "image_sha256": "b" * 64}
            changes["image_evidence"] = make_receipt(
                self.root, data, tool, "image",
                {"native_binary_sha256": "a" * 64}, "b" * 64)
            if stage == "pilot":
                changes["pilot_evidence"] = make_receipt(
                    self.root, data, tool, "pilot", {
                        "physical": {"source_input_sha256": "c" * 64,
                                     "status": "success"},
                        "synthetic": {"source_input_sha256": "d" * 64,
                                      "status": "success"}}, "b" * 64)
            promotions[tool] = changes
        return promotion_registry(self.root, promotions)

    def test_source_pinned_roster_has_no_eligible_arm(self):
        with self.assertRaisesRegex(ValueError, "no pilot/image-proof"):
            sched.build_plan(REGISTRY, self.source(), self.px)

    def test_image_proof_is_required_for_admission(self):
        data = json.loads(REGISTRY.read_text())
        item = next(x for x in data["candidates"] if x["id"] == "skesa")
        item.update(status="image-pinned", image_sha256="b" * 64)
        registry = write_json(self.root / "no-proof.json", data)
        with self.assertRaisesRegex(ValueError, "image proof|image receipt"):
            sched.build_plan(registry, self.source(), self.px)

    def test_pilot_proof_promotes_tools_in_registry_order(self):
        registry = self.promoted_registry()
        plan = sched.build_plan(registry, self.source(), self.px)
        self.assertEqual(plan["tools"], list(TOOLS))
        self.assertEqual(plan["total_arms"], 2 * 662)
        self.assertEqual(plan["pending_arms"], 2 * 662)
        self.assertEqual([a["alias"] for a in plan["pending"][:198]],
                         [sched._alias(i, "physical")
                          for i in range(1, 199)])
        self.assertEqual(plan["pending"][198]["tool_id"], "minia")
        self.assertEqual(plan["pending"][198]["alias"], "PX-R001")
        self.assertEqual(plan["pending"][396]["alias"], "PX-H001")
        self.assertEqual(plan["pending"][396]["tool_id"], "skesa")
        self.assertEqual(plan["pending"][860]["alias"], "PX-H001")
        self.assertEqual(plan["pending"][860]["tool_id"], "minia")
        self.assertTrue(all(a["cohort"] == "physical"
                            for a in plan["pending"][:396]))
        self.assertTrue(all(a["cohort"] == "synthetic"
                            for a in plan["pending"][396:]))
        self.assertFalse(plan["qualifying"])

    def _remap_registry(self, **overrides):
        value = {
            "schema": remap_diagnostic.REGISTRY_SCHEMA,
            "tool_id": remap_diagnostic.TOOL_ID,
            "label": remap_diagnostic.LABEL,
            "method_kind": remap_diagnostic.METHOD_KIND,
            "de_novo": False,
            "invocation": "micall analyze sample /reads/R1.fastq.gz /reads/R2.fastq.gz /results --all_projects",
            "image": {"sha256": self.base_image_id,
                      "reuse": "frozen-clinical-base"},
            "source_commit": "a" * 40,
            "frozen_master_commit": "a" * 40,
            "reference_panel_sha256": "c" * 64,
            "inputs": {"real": "d" * 64, "synthetic": "e" * 64},
            "guard": {"max_wall_seconds": 2400, "max_rss_bytes": 4_000_000_000,
                      "cpu_allocation": 2, "exclusive_execution_slot": True,
                      "kernel_enforcement": False,
                      "minimum_free_bytes": 32 * 1024 ** 3},
            "base_contract": dict(self.base_contract),
            "acceptance_effect": "none",
            "enabled": True,
        }
        value.update(overrides)
        return write_json(self.px / sched.REMAP_REGISTRY_NAME, value)

    def _remap_receipt(self, alias, status="failed", input_sha256=None,
                       manifest_sha256=None, image_digest=None, image_id=None):
        receipt = {"schema": remap_runner.RECEIPT_SCHEMA, "alias": alias,
                   "cohort": "real", "status": status,
                   "qualification_claim": "NONE", "de_novo": False,
                   "inputs": {"canonical_manifest_sha256":
                              manifest_sha256 or "d" * 64,
                              "read_sha256": input_sha256 or {}},
                   "image": {"id": image_id or "b" * 64,
                             "digest": image_digest or remap_runner.IMAGE_DIGEST,
                             "reuse": "frozen-clinical-base", "rebuilt": False},
                   "source": {"commit": "a" * 40}}
        receipt["receipt_sha256"] = remap_runner.digest(receipt)
        return write_json(self.px / sched.REMAP_RECEIPT_DIR / (alias + ".json"),
                          receipt)

    def test_missing_remap_arms_outrank_ordinary_px(self):
        self._remap_registry()
        plan = sched.build_plan(self.promoted_registry(), self.source(), self.px)
        self.assertEqual(plan["qualifying"], False)
        self.assertNotIn(sched.REMAP_TOOL_ID, plan["tools"])
        self.assertEqual(len(plan["remap_all_ids"]), 198)
        self.assertEqual(plan["remap_pending"][0]["alias"], "R001")
        pending = sched.resume(plan, self.px)
        self.assertEqual([a["alias"] for a in pending[:3]],
                         ["R001", "R002", "R003"])
        self.assertEqual(pending[197]["alias"], "R198")
        # Fake source has no per-case truth artifacts, so synthetic arms are
        # rejected rather than queued; physical hashes are all present.
        self.assertEqual(len(pending), 198 + 1324)
        self.assertTrue(all(not a["alias"].startswith("H") for a in pending))
        self.assertEqual(pending[198]["tool_id"], "skesa")

    def test_remap_receipts_advance_only_past_completed_arms(self):
        self._remap_registry()
        plan = sched.build_plan(self.promoted_registry(), self.source(), self.px)
        for alias, status, index in (("R001", "measured", 0),
                                     ("R002", "failed", 1)):
            arm0 = plan["remap_arms"][index]
            self._remap_receipt(alias, status=status,
                                input_sha256=arm0["input_sha256"],
                                manifest_sha256=arm0["manifest_sha256"],
                                image_digest=arm0["image_digest"],
                                image_id=arm0["image_sha256"])
        pending = sched.resume(plan, self.px)
        self.assertEqual([a["alias"] for a in pending[:2]], ["R003", "R004"])
        arm = dict(plan["remap_arms"][0])
        self.assertIsNotNone(sched.verify_remap_receipt(self.px, arm))

    def test_genuine_shape_r001_receipt_binds_one_case_manifest(self):
        """Actual R001 field shape: one-case manifest, not cohort manifest."""
        arm = {"alias": "R001", "cohort": "physical",
               "input_sha256": {
                   "R1": "680e9daf815205f166731de6b986bce3a67a1f4a83fee5dffce6b0bb7dd41862",
                   "R2": "95717103a1462813a1e05bda79b75e82f165976c62b8fd7d178cb69ca39f468f"},
               "manifest_sha256": "0458bf5e59daf575203594355fac7a5f81f27a07ef80c61e43121dd201074ca8",
               "cohort_manifest_sha256": "4478ed222b4ace8f6b1c7eaa66d338ba14c4962c00b298089f8af48837169192",
               "source_commit": "8458f9e5d34c39a6694b1fb6a40e055d7ce89553",
               "image_sha256": "da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad",
               "image_digest": remap_runner.IMAGE_DIGEST}
        receipt = {"schema": remap_runner.RECEIPT_SCHEMA, "alias": "R001",
                   "cohort": "real", "status": "failed",
                   "qualification_claim": "NONE", "de_novo": False,
                   "failure_reason": "posthoc_scoring_error:ValueError",
                   "inputs": {"canonical_manifest_sha256": arm["manifest_sha256"],
                              "read_sha256": dict(arm["input_sha256"]),
                              "original_input_binding": {
                                  "schema": gexec.BINDING_SCHEMA,
                                  "alias": "R001", "cohort": "real",
                                  "source_verified": True,
                                  "original_manifest_sha256":
                                      gexec.ORIGINAL_MANIFEST_SHA256,
                                  "read_sha256": dict(arm["input_sha256"])}},
                   "image": {"id": arm["image_sha256"],
                             "digest": remap_runner.IMAGE_DIGEST},
                   "source": {"commit": arm["source_commit"]}}
        receipt["receipt_sha256"] = remap_runner.digest(receipt)
        path = sched.remap_receipt_path(self.px, "R001")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt))
        # Historic receipt and the misidentified old image are NOT admitted
        # under the new independently attested base contract.
        self.assertIsNone(sched.verify_remap_receipt(self.px, arm))
        receipt["inputs"]["original_input_binding"]["source_verified"] = False
        receipt["receipt_sha256"] = remap_runner.digest(
            {k: v for k, v in receipt.items() if k != "receipt_sha256"})
        path.write_text(json.dumps(receipt))
        self.assertIsNone(sched.verify_remap_receipt(self.px, arm))
        receipt["inputs"]["original_input_binding"]["source_verified"] = True
        receipt["receipt_sha256"] = remap_runner.digest(
            {k: v for k, v in receipt.items() if k != "receipt_sha256"})
        # Whole-cohort manifest is NOT a valid one-case binding.
        receipt["inputs"]["canonical_manifest_sha256"] = arm["cohort_manifest_sha256"]
        receipt["receipt_sha256"] = remap_runner.digest(
            {k: v for k, v in receipt.items() if k != "receipt_sha256"})
        path.write_text(json.dumps(receipt))
        self.assertIsNone(sched.verify_remap_receipt(self.px, arm))

    def test_cli_plan_identity_matches_dispatch_run_id(self):
        from assembler_bench import guarded_canary_launcher as launcher
        for alias, cohort, prefix in (("R001", "real", "remap-real-"),
                                      ("H001", "synthetic", "remap-synthetic-")):
            case = remap_runner.Case(
                alias=alias, cohort=cohort, r1_sha256="a" * 64,
                r2_sha256="b" * 64, reads_dir=str(self.px),
                attempt_dir=str(self.px), timer=str(self.px / "timer.json"),
                cidfile=str(self.px / "cid"), storage_root=str(self.px),
                runroot=str(self.px),
                name=f"podman-name-remap-{alias}-token123",
                stamp="20261128T220000Z",
                token="token123")
            with (patch.object(launcher, "verify_isolated_reads",
                               return_value=None),
                  patch.object(launcher, "assert_reference_blind",
                               return_value=None)):
                plan = remap_runner.plan_case(
                    case, remap_runner.input_manifest([case]),
                    stamp="20261128T220000Z", token="token123")
            self.assertTrue(plan["run_id"].startswith(prefix))
            self.assertEqual(plan["run_id"],
                             f"{prefix}20261128t220000z-token123")

    def test_r001_legacy_recovery_never_suppresses_new_base_measurement(self):
        # The published R001 row is now a genuine upstream-base measurement.
        # Historic recovery evidence must never authorize an unconditional
        # skip, and the canonical arm remains in the verified queue.
        self.assertFalse(sched.verified_remap_recovery("R001"))
        self._remap_registry()
        plan = sched.build_plan(self.promoted_registry(), self.source(), self.px)
        self.assertIn("micall-remap-physical-R001", plan["remap_all_ids"])
        bad = json.loads(sched.SITE_EVIDENCE.read_bytes())
        row = next(a for a in bad["assemblers"] if a.get("id") == "micall-remap")
        case = next(c for c in row["cases"]
                    if c.get("canonical_alias") == "R001")
        case["original_receipt_sha256"] = "0" * 64
        path = self.root / "altered-evidence.json"
        path.write_text(json.dumps(bad))
        self.assertFalse(sched.verified_remap_recovery("R001", path))
        self.assertFalse(sched.verified_remap_recovery("R002"))

    def test_old_ivanka_image_and_nonbaseline_labels_are_rejected(self):
        self._remap_registry()
        path = self.px / sched.REMAP_REGISTRY_NAME
        for mutation in (
                lambda r: (r.update(image=dict(r["image"],
                                               sha256=sched.REMAP_OLD_IMAGE_ID)),
                           r["base_contract"].update(
                               upstream_base_image_sha256=sched.REMAP_OLD_IMAGE_ID)),
                lambda r: r["base_contract"].update(oci_digest="f" * 64),
                lambda r: r["base_contract"].update(slsa_sha256="f" * 64)):
            self._remap_registry()
            registry = json.loads(path.read_text())
            mutation(registry)
            path.write_text(json.dumps(registry))
            plan = sched.build_plan(self.promoted_registry(), self.source(),
                                    self.px)
            self.assertEqual(plan["remap_arms"], [])

    def test_frozen_base_contract_blocks_old_ivanka_image_and_missing_proof(self):
        self._remap_registry()
        path = self.px / sched.REMAP_REGISTRY_NAME
        registry = json.loads(path.read_text())
        registry["base_contract"]["forbidden_image_ids"] = [
            registry["image"]["sha256"]]
        path.write_text(json.dumps(registry))
        plan = sched.build_plan(self.promoted_registry(), self.source(), self.px)
        self.assertEqual(plan["remap_arms"], [])

        registry["base_contract"]["forbidden_image_ids"] = ["a" * 64]
        registry.pop("base_contract")
        path.write_text(json.dumps(registry))
        plan = sched.build_plan(self.promoted_registry(), self.source(), self.px)
        self.assertEqual(plan["remap_arms"], [])

    def test_wrong_image_fields_and_infra_failure_are_not_terminal(self):
        self._remap_registry()
        plan = sched.build_plan(self.promoted_registry(), self.source(), self.px)
        arm = dict(plan["remap_arms"][0])
        path = self.px / sched.REMAP_RECEIPT_DIR / "R002.json"
        receipt = json.loads(self._remap_receipt(
            "R002", input_sha256=arm["input_sha256"],
            manifest_sha256=arm["manifest_sha256"],
            image_digest=arm["image_digest"]).read_text())
        receipt["image"] = {"sha256": "b" * 64}
        receipt["receipt_sha256"] = remap_runner.digest(
            {k: v for k, v in receipt.items() if k != "receipt_sha256"})
        path.write_text(json.dumps(receipt))
        self.assertIsNone(sched.verify_remap_receipt(self.px, arm))

        receipt = json.loads(self._remap_receipt(
            "R002", status="failed", input_sha256=arm["input_sha256"],
            manifest_sha256=arm["manifest_sha256"],
            image_digest=arm["image_digest"]).read_text())
        receipt["failure_reason"] = "missing_exit_status"
        receipt["receipt_sha256"] = remap_runner.digest(
            {k: v for k, v in receipt.items() if k != "receipt_sha256"})
        path.write_text(json.dumps(receipt))
        self.assertIsNone(sched.verify_remap_receipt(self.px, arm))

    def test_blocked_or_finished_remap_falls_back_to_ordinary_px(self):
        for registry in (self._remap_registry(enabled=False), None):
            if registry is None:
                (self.px / sched.REMAP_REGISTRY_NAME).write_text("{invalid")
            plan = sched.build_plan(self.promoted_registry(), self.source(),
                                    self.px)
            self.assertEqual(plan["remap_pending"], [])
            self.assertEqual(sched.resume(plan, self.px)[0]["tool_id"], "skesa")

    def test_remap_checkpoint_completion_is_not_unknown(self):
        self._remap_registry()
        plan = sched.build_plan(self.promoted_registry(), self.source(), self.px)
        sched.write_checkpoint(self.px, plan,
                               ["micall-remap-physical-R001"])
        self.assertEqual(sched.resume(plan, self.px)[0]["alias"], "R001")

    def test_each_plan_hashes_attested_inputs_once_and_revalidates(self):
        physical = cases_for("physical", self.r1, self.r2)
        synthetic = cases_for("synthetic", self.r1, self.r2)
        expected = {case.source_id: case.input_hashes() for case in synthetic}
        source = sched.CohortSource(physical, synthetic,
                                    attested_inputs={"synthetic": expected})
        registry = self.promoted_registry()
        calls = {}
        original = sched.CasePair.input_hashes

        def tracked(case):
            key = (case.cohort, case.alias)
            calls[key] = calls.get(key, 0) + 1
            return original(case)

        with patch.object(sched.CasePair, "input_hashes", tracked):
            plan = sched.build_plan(registry, source, self.px)
        self.assertEqual(len(calls), 662)
        self.assertEqual(set(calls.values()), {1})
        self.assertEqual(plan["total_arms"], 2 * 662)
        self.r2.write_bytes(b"changed after first plan")
        with self.assertRaisesRegex(ValueError, "attested paired input SHA mismatch"):
            sched.build_plan(registry, source, self.px)

    def test_cohort_size_and_alias_validation(self):
        cases = cases_for("physical", self.r1, self.r2)[:197]
        with self.assertRaisesRegex(ValueError, "cohort size"):
            sched.CohortSource(cases, [])
        cases = cases_for("physical", self.r1, self.r2)
        cases[0] = sched.CasePair(cases[0].source_id, "PX-H001", "physical",
                                  self.r1, self.r2)
        with self.assertRaisesRegex(ValueError, "canonical original alias"):
            sched.CohortSource(cases, cases_for("synthetic", self.r1, self.r2))

    def test_read_derived_seed_provenance_is_enforced(self):
        cases = cases_for("physical", self.r1, self.r2)
        first = cases[0]
        cases[0] = sched.CasePair(first.source_id, first.alias, first.cohort,
                                  self.r1, self.r2, seeds=self.r1,
                                  seeds_provenance={"kind": "reference-derived"})
        with self.assertRaisesRegex(ValueError, "read-derived"):
            sched.CohortSource(cases, cases_for("synthetic", self.r1, self.r2))

    def test_success_and_failure_receipts_are_terminal_and_resumable(self):
        registry = self.promoted_registry()
        plan = sched.build_plan(registry, self.source(), self.px)
        output = self.root / "conseq.csv"
        output.write_bytes(b"consensus\n")
        first, second = plan["pending"][0], plan["pending"][1]
        good = sched.record_outcome(self.px, first, output, "success",
                                    seconds=12.5, peak_rss=3_000_000_000)
        self.assertEqual(good["output_sha256"], sha(output))
        sched.record_outcome(self.px, second, None, "failure",
                             failure_reason="timeout")
        self.assertEqual(sched.verify_receipt(self.px, first), good)
        resumed = sched.build_plan(registry, self.source(), self.px)
        self.assertEqual(resumed["accepted_arms"], 2)
        self.assertEqual(resumed["pending_arms"], 2 * 662 - 2)
        remaining = {sched.receipt_id(a) for a in resumed["pending"]}
        self.assertNotIn(sched.receipt_id(first), remaining)
        self.assertNotIn(sched.receipt_id(second), remaining)

    def test_legacy_preserved_attempt_without_index_stays_resumable(self):
        registry = self.promoted_registry()
        arm = sched.build_plan(registry, self.source(), self.px)["pending"][0]
        sched.record_outcome(self.px, arm, None, "failure",
                             failure_reason="disk_stop")
        terminal = sched.record_outcome(self.px, arm, None, "failure",
                                        failure_reason="disk_stop")
        self.assertEqual(terminal["attempt"], 2)
        preserved = sched.attempt_path(self.px, arm, 1)
        legacy = json.loads(preserved.read_text())
        legacy.pop("attempt")
        write_json(preserved, legacy)
        # The exact historical shape (no attempt key, disk_stop, attempt-001)
        # is bound to its path and does not block a legitimate retry.
        self.assertEqual(sched.verify_receipt(self.px, arm)["attempt"], 2)
        # Strict classification still applies to the legacy file.
        legacy["failure_reason"] = "timeout"
        write_json(preserved, legacy)
        with self.assertRaisesRegex(ValueError, "only infrastructure failures"):
            sched.verify_receipt(self.px, arm)

    def test_outcomes_fail_closed(self):
        registry = self.promoted_registry()
        arm = sched.build_plan(registry, self.source(), self.px)["pending"][0]
        output = self.root / "conseq.csv"
        output.write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "terminal"):
            sched.record_outcome(self.px, arm, output, "running")
        with self.assertRaisesRegex(ValueError, "positive runtime"):
            sched.record_outcome(self.px, arm, output, "success", seconds=0)
        with self.assertRaisesRegex(ValueError, "final MAX"):
            sched.record_outcome(self.px, arm, output.with_name("contigs.fa"),
                                 "success", seconds=1)
        with self.assertRaisesRegex(ValueError, "unclassified failure"):
            sched.record_outcome(self.px, arm, None, "failure", failure_reason="oops")
        sched.record_outcome(self.px, arm, output, "success", seconds=1)
        with self.assertRaisesRegex(ValueError, "not be recomputed"):
            sched.record_outcome(self.px, arm, output, "success", seconds=2)

    def test_tampered_receipt_or_index_stops_resume(self):
        registry = self.promoted_registry()
        arm = sched.build_plan(registry, self.source(), self.px)["pending"][0]
        output = self.root / "conseq.csv"
        output.write_bytes(b"x")
        sched.record_outcome(self.px, arm, output, "success", seconds=1)
        path = sched.receipt_path(self.px, arm)
        raw = json.loads(path.read_text())
        raw["output_sha256"] = "0" * 64
        path.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "unindexed or changed"):
            sched.verify_receipt(self.px, arm)
        with self.assertRaisesRegex(ValueError, "unindexed or changed"):
            sched.build_plan(registry, self.source(), self.px)

    def test_private_paths_never_reach_public_structures(self):
        with self.assertRaisesRegex(ValueError, "private identifier"):
            sched._assert_public({"path": "/workspace/secret-R1.fastq.gz"})
        view = self.source().public_view()
        self.assertNotIn(".fastq", json.dumps(view))
        self.assertNotIn("/workspace", json.dumps(view))
        registry = self.promoted_registry()
        plan = sched.build_plan(registry, self.source(), self.px)
        self.assertNotIn(".fastq", json.dumps(plan))

    def test_posthoc_scorer_is_source_frozen_and_bound_to_hashed_output(self):
        class FrozenScorer:
            source_sha256 = "e" * 64

            def score(self, alias, cohort, output_sha256):
                return {"alias": alias, "outcome": "success",
                        "score": 101.5, "seconds": 3.25,
                        "output_sha256": output_sha256}

        registry = self.promoted_registry()
        arm = sched.build_plan(registry, self.source(), self.px)["pending"][0]
        with self.assertRaisesRegex(ValueError, "terminal successful"):
            sched.posthoc_score(self.px, arm, FrozenScorer(), "e" * 64)
        output = self.root / "conseq.csv"
        output.write_bytes(b"x")
        sched.record_outcome(self.px, arm, output, "success", seconds=1)
        result = sched.posthoc_score(self.px, arm, FrozenScorer(), "e" * 64)
        self.assertEqual(result["schema"], sched.RESULT_SCHEMA)
        self.assertEqual(result["expected_sample_count"], 198)
        path, digest = sched.write_results(self.px, arm, result)
        self.assertEqual(digest, sha(path))
        with self.assertRaisesRegex(ValueError, "scorer identity changed"):
            sched.posthoc_score(self.px, arm, FrozenScorer(), "f" * 64)

    def test_checkpoint_is_atomic_verified_and_never_authoritative(self):
        registry = self.promoted_registry()
        plan = sched.build_plan(registry, self.source(), self.px)
        with (patch.object(sched.os, "replace", side_effect=OSError("crash")),
              self.assertRaises(OSError)):
            sched.write_checkpoint(self.px, plan, [])
        self.assertFalse(sched.checkpoint_path(self.px).exists())
        self.assertEqual(sched.resume(plan, self.px), plan["pending"])
        arm = plan["pending"][0]
        sched.write_checkpoint(self.px, plan, [sched.receipt_id(arm)])
        # A checkpoint hint never authorizes skipping without a terminal receipt.
        self.assertEqual(sched.resume(plan, self.px), plan["pending"])
        output = self.root / "conseq.csv"
        output.write_bytes(b"x")
        sched.record_outcome(self.px, arm, output, "success", seconds=1)
        self.assertEqual(sched.resume(plan, self.px), plan["pending"][1:])
        raw = json.loads(sched.checkpoint_path(self.px).read_text())
        raw["completed"].append("not-an-arm")
        sched.checkpoint_path(self.px).write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError, "unknown arm"):
            sched.resume(plan, self.px)

    def test_admission_reuses_capped_guard_and_stops_on_disk_pressure(self):
        registry = self.promoted_registry()
        root = self.px
        store = self.root / "store"
        store.mkdir(exist_ok=True)
        baseline = {"schema": "ivanka.exploratory.storage-baseline.v1",
                    "root": str(root), "image_store": str(store),
                    "workspace": str(self.root), "base_store_bytes": 0,
                    "frozen_manifest_sha256":
                        "9db6e1b569b17aed8b7e96abea495b09374e609478834371e2943b16df36884f",
                    "active_job": None}
        scoped = json.loads(REGISTRY.read_text())["policy"]
        scoped["dedicated_image_store_root"] = str(store)
        scoped["dedicated_podman_storage_conf"] = str(self.root / "storage.conf")
        patched = patch.object(sched.exploratory_policy, "checked",
                               return_value={"policy": scoped})
        patched.start()
        self.addCleanup(patched.stop)
        with patch("assembler_bench.exploratory_space.available",
                   return_value=100 * 1024**3):
            decision = sched.admit_arm(registry, baseline, root, 1024**3)
        self.assertEqual(decision["admitted_reservation_bytes"], 1024**3)
        with (patch("assembler_bench.exploratory_space.available",
                    return_value=0),
              self.assertRaisesRegex(ValueError, "disk budget|workspace reserve")):
            sched.admit_arm(registry, baseline, root, 1024**3)
        with self.assertRaisesRegex(ValueError, "reservation"):
            sched.admit_arm(registry, baseline, root, 8 * 1024**3)


    def _contract_registry(self):
        return {"image": {"sha256": self.base_image_id,
                          "reuse": "frozen-clinical-base"},
                "base_contract": json.loads(json.dumps(self.base_contract))}

    def _fresh_pinned_registry(self, name):
        """A second hermetic chain whose exact bytes become the pinned pins."""
        root = self.root / name
        root.mkdir()
        contract, image_id, hashes = make_base_contract(root)
        for key, value in hashes.items():
            patcher = patch.object(sched, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return {"image": {"sha256": image_id, "reuse": "frozen-clinical-base"},
                "base_contract": contract}

    def test_synthetic_self_consistent_wrong_artifact_is_rejected(self):
        # A complete, internally consistent chain for DIFFERENT bytes must not
        # be admitted: only the exact independently attested artifacts count.
        self.assertTrue(sched.validate_remap_base_contract(
            self._contract_registry()))
        wrong_root = self.root / "wrong-chain"
        wrong_root.mkdir()
        wrong_contract, wrong_id, _ = make_base_contract(wrong_root, "wrong")
        reg = {"image": {"sha256": wrong_id, "reuse": "frozen-clinical-base"},
               "base_contract": wrong_contract}
        self.assertFalse(sched.validate_remap_base_contract(reg))
        self._remap_registry()
        path = self.px / sched.REMAP_REGISTRY_NAME
        value = json.loads(path.read_text())
        value["image"]["sha256"] = wrong_id
        value["base_contract"] = wrong_contract
        path.write_text(json.dumps(value))
        plan = sched.build_plan(self.promoted_registry(), self.source(), self.px)
        self.assertEqual(plan["remap_arms"], [])

    def test_exact_descriptors_and_provenance_are_enforced(self):
        # manifest.config.digest must equal the exact config hash.
        reg = self._fresh_pinned_registry("descriptor")
        c = reg["base_contract"]
        p = Path(c["manifest_path"])
        data = json.loads(p.read_text())
        data["config"]["digest"] = "sha256:" + "f" * 64
        p.write_text(json.dumps(data))
        new = sha(p)
        c.update(oci_digest=new, upstream_base_oci_digest=new)
        with patch.object(sched, "REMAP_UPSTREAM_MANIFEST_SHA256", new):
            self.assertFalse(sched.validate_remap_base_contract(reg))

        # attestation layer must bind the exact SLSA envelope.
        reg = self._fresh_pinned_registry("layer")
        c = reg["base_contract"]
        p = Path(c["attestation_manifest_path"])
        data = json.loads(p.read_text())
        data["layers"][0]["digest"] = "sha256:" + "f" * 64
        p.write_text(json.dumps(data))
        new = sha(p)
        c["attestation_manifest_sha256"] = new
        with patch.object(sched, "REMAP_UPSTREAM_ATTEST_MANIFEST_SHA256", new):
            self.assertFalse(sched.validate_remap_base_contract(reg))

        # attestation subject must be the exact image manifest.
        reg = self._fresh_pinned_registry("subject")
        c = reg["base_contract"]
        p = Path(c["attestation_manifest_path"])
        data = json.loads(p.read_text())
        data["subject"]["digest"] = "sha256:" + "f" * 64
        p.write_text(json.dumps(data))
        new = sha(p)
        c["attestation_manifest_sha256"] = new
        with patch.object(sched, "REMAP_UPSTREAM_ATTEST_MANIFEST_SHA256", new):
            self.assertFalse(sched.validate_remap_base_contract(reg))

        # Exact source URL, workflow ref and workflow SHA from provenance.
        for name, mutate in (
            ("source-url", ("externalParameters", "vcs:source",
                            "https://example.org/other/MiCall")),
            ("workflow-ref", ("internal", "github_workflow_ref",
                              "evil/MiCall/.github/workflows/x.yml@refs/heads/x")),
            ("workflow-sha", ("internal", "github_workflow_sha", "f" * 40))):
            reg = self._fresh_pinned_registry(name)
            c = reg["base_contract"]
            section, key, value = mutate
            p = Path(c["slsa_path"])
            slsa = json.loads(p.read_text())
            definition = slsa["predicate"]["buildDefinition"]
            if section == "externalParameters":
                target = definition["externalParameters"]["request"]["root"][
                    "request"]["args"]
            else:
                target = definition["internalParameters"]
            target[key] = value
            p.write_text(json.dumps(slsa))
            new_slsa = sha(p)
            ap = Path(c["attestation_manifest_path"])
            att = json.loads(ap.read_text())
            att["layers"][0]["digest"] = "sha256:" + new_slsa
            ap.write_text(json.dumps(att))
            new_att = sha(ap)
            c.update(slsa_sha256=new_slsa,
                     attestation_manifest_sha256=new_att)
            with (patch.object(sched, "REMAP_UPSTREAM_SLSA_SHA256", new_slsa),
                  patch.object(sched,
                               "REMAP_UPSTREAM_ATTEST_MANIFEST_SHA256", new_att)):
                self.assertFalse(sched.validate_remap_base_contract(reg))

    def test_symlinks_and_missing_installed_source_proof_are_rejected(self):
        reg = self._fresh_pinned_registry("symlink")
        c = reg["base_contract"]
        linked = Path(c["slsa_path"]).with_name("slsa-link.json")
        linked.symlink_to(c["slsa_path"])
        c["slsa_path"] = str(linked)
        self.assertFalse(sched.validate_remap_base_contract(reg))

        reg = self._fresh_pinned_registry("proof-missing")
        c = reg["base_contract"]
        proof_hash = c["installed_source_proof_sha256"]
        # Rootfs diff_ids identity is NOT an installed-source proof.
        c["installed_source_proof_sha256"] = c["rootfs_layers_sha256"]
        self.assertFalse(sched.validate_remap_base_contract(reg))
        c["installed_source_proof_sha256"] = proof_hash
        Path(c["installed_source_proof_path"]).unlink()
        self.assertFalse(sched.validate_remap_base_contract(reg))

    def test_real_assembler_label_namespace_is_rejected(self):
        reg = self._fresh_pinned_registry("label")
        c = reg["base_contract"]
        cp = Path(c["config_path"])
        config = json.loads(cp.read_text())
        config["config"]["Labels"][sched.REMAP_LABEL_ASSEMBLER] = "ivanka"
        cp.write_text(json.dumps(config))
        cfg_sha = sha(cp)
        mp = Path(c["manifest_path"])
        manifest = json.loads(mp.read_text())
        manifest["config"]["digest"] = "sha256:" + cfg_sha
        mp.write_text(json.dumps(manifest))
        man_sha = sha(mp)
        sp = Path(c["slsa_path"])
        slsa = json.loads(sp.read_text())
        slsa["subject"][0]["digest"]["sha256"] = man_sha
        sp.write_text(json.dumps(slsa))
        slsa_sha = sha(sp)
        ap = Path(c["attestation_manifest_path"])
        att = json.loads(ap.read_text())
        att["subject"]["digest"] = "sha256:" + man_sha
        att["layers"][0]["digest"] = "sha256:" + slsa_sha
        ap.write_text(json.dumps(att))
        att_sha = sha(ap)
        pp = Path(c["installed_source_proof_path"])
        proof = json.loads(pp.read_text())
        proof["image_id"] = cfg_sha
        proof["oci_digest"] = man_sha
        pp.write_text(json.dumps(proof))
        proof_sha = sha(pp)
        reg["image"]["sha256"] = cfg_sha
        c.update(upstream_base_image_sha256=cfg_sha,
                 upstream_base_oci_digest=man_sha, oci_digest=man_sha,
                 slsa_sha256=slsa_sha, attestation_manifest_sha256=att_sha,
                 installed_source_proof_sha256=proof_sha)
        with (patch.object(sched, "REMAP_UPSTREAM_CONFIG_SHA256", cfg_sha),
              patch.object(sched, "REMAP_UPSTREAM_MANIFEST_SHA256", man_sha),
              patch.object(sched,
                           "REMAP_UPSTREAM_ATTEST_MANIFEST_SHA256", att_sha),
              patch.object(sched, "REMAP_UPSTREAM_SLSA_SHA256", slsa_sha)):
            self.assertFalse(sched.validate_remap_base_contract(reg))


if __name__ == "__main__":
    unittest.main()
