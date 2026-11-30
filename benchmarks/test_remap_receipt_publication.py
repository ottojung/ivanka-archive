"""Source-only proofs for canonical remap receipt publication.

The staged-site test copies the repository's public site into a temp dir and
never writes to the live site or to the canonical receipt root.
"""
import copy
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from assembler_bench import current_publish
from assembler_bench import remap_cohort_publication as pub
from assembler_bench import remap_diagnostic as display
from assembler_bench import remap_pilot_controller as ctl
from assembler_bench import remap_runner as runner
from assembler_bench import site_build

from benchmarks.test_remap_cohort_publication import (
    make_cases, make_delivery, make_registry, make_report as make_public_report,
    measured_receipt)

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "bench"
GENUINE_RECEIPT = Path(
    "/workspace/ivanka-exploratory-ten-20261121/remap/receipts/R001.json")
GENUINE_PLAN = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r001-remap015ycf-attempt/plan.json")
COORDINATOR_REGISTRY = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r002-remap-registry-intent018-dc4d2507.json")
YCFL_PUBLICATION_REGISTRY = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r001-publication-registry-20261130.json")
YCFL_PUBLICATION_ROOT = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r001-publication-root-20261130")
YCFL_GRANT_TEMPLATE = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r002-grant-template-20261129.json")
YCFL_SCORING_PANEL = Path(
    "/workspace/twfJQwQ-v9ro-coordinator-artifacts/posthoc-panel-018f6ab2.json")
YCFL_SCHEDULING_PANEL = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r002-662-case-panel-20261129.json")
ONE_CASE_MANIFEST = (
    "0458bf5e59daf575203594355fac7a5f81f27a07ef80c61e43121dd201074ca8")
FROZEN_SCHEDULING_MANIFEST = (
    "4478ed222b4ace8f6b1c7eaa66d338ba14c4962c00b298089f8af48837169192")


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")


class ReceiptDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.delivery, _ = make_delivery(
            self.root / "case", "real", ["R001"], ["measured"])
        self.receipt = self.delivery["receipts"][0]
        self.plan = self.delivery["plans"][0]
        write_json(self.root / "remap/receipts/R001.json", self.receipt)
        write_json(self.root / "remap/attempts/R001/plan.json", self.plan)

    def test_receipt_is_joined_to_its_attested_plan(self):
        deliveries, files = pub.load_deliveries(self.root)
        self.assertEqual(list(deliveries), ["real"])
        self.assertEqual(len(deliveries["real"]), 1)
        group = deliveries["real"][0]
        self.assertEqual(group["run_id"], self.delivery["run_id"])
        self.assertEqual([item["alias"] for item in group["receipts"]],
                         ["R001"])
        self.assertEqual(group["plans"], [self.plan])
        self.assertEqual(
            files["receipt_files"]["R001"],
            hashlib.sha256((self.root / "remap/receipts/R001.json").read_bytes()
                           ).hexdigest())

    def test_receipt_without_a_plan_is_refused(self):
        (self.root / "remap/attempts/R001/plan.json").unlink()
        with self.assertRaisesRegex(ValueError, "lacks its attested plan"):
            pub.load_deliveries(self.root)

    def test_receipt_filename_must_match_alias(self):
        path = self.root / "remap/receipts/R002.json"
        write_json(path, self.receipt)
        with self.assertRaisesRegex(ValueError, "filename disagrees"):
            pub.load_deliveries(self.root)

    def test_synthetic_receipt_is_joined_to_its_attested_plan(self):
        synth, _ = make_delivery(
            self.root / "synthetic", "synthetic", ["H001"], ["measured"])
        write_json(self.root / "remap/receipts/H001.json",
                   synth["receipts"][0])
        write_json(self.root / "remap/attempts/H001/plan.json",
                   synth["plans"][0])
        deliveries, files = pub.load_deliveries(self.root)
        self.assertEqual(set(deliveries), {"real", "synthetic"})
        self.assertEqual([item["alias"] for item in
                          deliveries["synthetic"][0]["receipts"]], ["H001"])
        self.assertEqual(
            files["receipt_files"]["H001"],
            hashlib.sha256((self.root / "remap/receipts/H001.json").read_bytes()
                           ).hexdigest())


class PublicationRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        delivery, _ = make_delivery(
            self.root / "case", "real", ["R001"], ["measured"])
        self.delivery = delivery
        self.receipt = delivery["receipts"][0]
        self.plan = delivery["plans"][0]
        self.registry = make_registry({"real": delivery})
        self.registry["guard"].pop("minimum_free_bytes")

    def test_exact_upstream_base_registry_is_accepted(self):
        self.assertIs(pub.verify_publication_registry(self.registry),
                      self.registry)

    def test_retired_image_is_refused(self):
        self.registry["image"]["sha256"] = (
            "da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad")
        with self.assertRaisesRegex(ValueError, "exact upstream base"):
            pub.verify_publication_registry(self.registry)

    def test_space_gate_is_refused(self):
        self.registry["guard"]["minimum_free_bytes"] = 32 * 1024 ** 3
        with self.assertRaisesRegex(ValueError, "space gate"):
            pub.verify_publication_registry(self.registry)

    def test_wrong_frozen_panel_is_refused(self):
        self.registry["reference_panel_sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "frozen scoring panel"):
            pub.verify_publication_registry(self.registry)

    def test_scheduling_manifest_is_not_a_cohort_input_manifest(self):
        self.registry["inputs"]["real"] = FROZEN_SCHEDULING_MANIFEST
        write_json(self.root / "remap/receipts/R001.json", self.receipt)
        write_json(self.root / "remap/attempts/R001/plan.json", self.plan)
        deliveries, _ = pub.load_deliveries(self.root)
        group = deliveries["real"][0]
        mapping = ctl.attested_input_mapping(group["plans"])
        with self.assertRaisesRegex(ValueError, "different cohort manifest"):
            display.merge_diagnostic_report(
                make_public_report({"real": group}), self.registry,
                runner.build_rows(
                    group["receipts"],
                    run_id=group["run_id"], cohort="real"),
                attested_inputs=mapping)


@unittest.skipUnless(
    SITE.is_dir() and GENUINE_RECEIPT.is_file() and GENUINE_PLAN.is_file()
    and COORDINATOR_REGISTRY.is_file(),
    "genuine staged publication evidence not present")
class GenuineStagedPublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.stage = Path(self.tmp.name)
        self.site = self.stage / "bench"
        shutil.copytree(SITE, self.site)
        self.root = self.stage / "root"
        receipts = self.root / "remap" / "receipts"
        attempts = self.root / "remap" / "attempts" / "R001"
        receipts.mkdir(parents=True)
        attempts.mkdir(parents=True)
        shutil.copyfile(GENUINE_RECEIPT, receipts / "R001.json")
        shutil.copyfile(GENUINE_PLAN, attempts / "plan.json")
        registry = json.loads(COORDINATOR_REGISTRY.read_text())
        registry["inputs"] = {"real": ONE_CASE_MANIFEST}
        self.registry = self.stage / "registry.json"
        self.registry.write_text(
            json.dumps(registry, sort_keys=True, indent=2) + "\n")

    def test_publication_is_atomic_idempotent_and_valid(self):
        receipt_bytes = (self.root / "remap/receipts/R001.json").read_bytes()
        proof = pub.publish_remap_receipts(
            site=self.site, root=self.root, registry=self.registry)
        self.assertEqual(proof["status"], "published")
        self.assertEqual(proof["case_count"], 1)
        self.assertEqual(proof["files"]["receipt_files"]["R001"],
                         hashlib.sha256(receipt_bytes).hexdigest())
        self.assertEqual(proof["cohorts"][0]["cohort"], "real")
        self.assertEqual(proof["cohorts"][0]["status_counts"],
                         {"measured": 1})
        site_build.validate_public_site(self.site)
        report = json.loads((self.site / "data/runs.json").read_text())
        real = next(run for run in report["runs"]
                    if run["cohort"] == "real")
        methods = [item for item in real["measurement_deliveries"]
                   if item["id"] == runner.TOOL_ID]
        self.assertEqual(len(methods), 1)
        self.assertEqual(methods[0]["reference_panel_sha256"],
                         runner.PANEL_SHA256)
        self.assertFalse((self.site / "data/runs.json.pending").exists())
        self.assertEqual(
            (self.root / "remap/receipts/R001.json").read_bytes(),
            receipt_bytes)
        again = pub.publish_remap_receipts(
            site=self.site, root=self.root, registry=self.registry)
        self.assertEqual(again["status"], "unchanged")


@unittest.skipUnless(SITE.is_dir() and COORDINATOR_REGISTRY.is_file(),
                     "staged publication evidence not present")
class SyntheticStagedPublicationTests(unittest.TestCase):
    """A synthetic receipt folds into both the synthetic and combined runs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.stage = Path(self.tmp.name)
        self.site = self.stage / "bench"
        shutil.copytree(SITE, self.site)
        self.root = self.stage / "root"
        self.delivery, _ = make_delivery(
            self.root / "case", "synthetic", ["H001"], ["measured"])
        write_json(self.root / "remap/receipts/H001.json",
                   self.delivery["receipts"][0])
        write_json(self.root / "remap/attempts/H001/plan.json",
                   self.delivery["plans"][0])
        registry = json.loads(COORDINATOR_REGISTRY.read_text())
        registry["inputs"] = {
            "synthetic": self.delivery["plans"][0]["inputs"][
                "canonical_manifest_sha256"]}
        self.registry = self.stage / "registry.json"
        self.registry.write_text(
            json.dumps(registry, sort_keys=True, indent=2) + "\n")
        self.report_path = self.site / "data" / "runs.json"

    def test_synthetic_publication_is_neutral_monotone_and_valid(self):
        before_bytes = self.report_path.read_bytes()
        before = json.loads(before_bytes)
        evidence_bytes = (self.site / "data/assembler-evidence.json").read_bytes()
        before_view = pub._digest(pub._decision_view(before))
        receipt_bytes = (self.root / "remap/receipts/H001.json").read_bytes()

        proof = pub.publish_remap_receipts(
            site=self.site, root=self.root, registry=self.registry)

        self.assertEqual(proof["status"], "published")
        self.assertEqual(proof["case_count"], 1)
        self.assertEqual(proof["cohorts"][0]["cohort"], "synthetic")
        self.assertEqual(proof["cohorts"][0]["status_counts"],
                         {"measured": 1})
        self.assertEqual(proof["qualification_view_digest"], before_view)
        self.assertEqual(
            proof["files"]["receipt_files"]["H001"],
            hashlib.sha256(receipt_bytes).hexdigest())

        after = json.loads(self.report_path.read_bytes())
        # Neutral: the independent evidence document and qualification view
        # are byte-for-byte unchanged by the diagnostic fold.
        self.assertEqual(
            (self.site / "data/assembler-evidence.json").read_bytes(),
            evidence_bytes)
        self.assertEqual(pub._digest(pub._decision_view(after)), before_view)
        current_publish.monotone(before, after)

        for run in after["runs"]:
            if run["cohort"] not in ("synthetic", "combined"):
                continue
            methods = [item for item in run.get("measurement_deliveries", [])
                       if item["id"] == runner.TOOL_ID]
            self.assertEqual(len(methods), 1)
            self.assertEqual(methods[0]["cohort"], "synthetic")
            self.assertEqual(methods[0]["reference_panel_sha256"],
                             runner.PANEL_SHA256)
            alias = "H001"
            sample = next((item for item in run["samples"]
                           if item["alias"] in (alias, "S-" + alias)), None)
            if sample is not None:
                self.assertEqual(sample["score"][runner.TOOL_ID], 12.5)

        site_build.validate_public_site(self.site)
        self.assertFalse((self.site / "data/runs.json.pending").exists())
        self.assertEqual(
            (self.root / "remap/receipts/H001.json").read_bytes(),
            receipt_bytes)
        again = pub.publish_remap_receipts(
            site=self.site, root=self.root, registry=self.registry)
        self.assertEqual(again["status"], "unchanged")
        self.assertEqual(again["cohorts"][0]["joined_samples"], 0)


@unittest.skipUnless(
    SITE.is_dir() and YCFL_PUBLICATION_REGISTRY.is_file()
    and YCFL_PUBLICATION_ROOT.is_dir() and YCFL_GRANT_TEMPLATE.is_file()
    and YCFL_SCORING_PANEL.is_file() and YCFL_SCHEDULING_PANEL.is_file(),
    "coordinator-specific evidence not present")
class CoordinatorConfigTests(unittest.TestCase):
    """Exact coordinator artifacts: publication registry vs scheduling set."""

    REGISTRY_SHA = (
        "483d94db50588583bd206e16ba509e9ed80d8e2bf858cd0206f1f22a9ca353da")
    GRANT_TEMPLATE_SHA = (
        "d9c3b1c1368320d48eaf6a0b1c822e9f9bb6a725ddd2c36f695c8fb99ef6c95e")
    SCHEDULING_PANEL_SHA = (
        "d976ce0ab3603a0733a58e4a435f3beb8dade25f19e3ea640dfab5525ea8562e")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.stage = Path(self.tmp.name)
        self.site = self.stage / "bench"
        shutil.copytree(SITE, self.site)

    def test_exact_coordinator_publication_registry_publishes(self):
        self.assertEqual(
            hashlib.sha256(YCFL_PUBLICATION_REGISTRY.read_bytes()).hexdigest(),
            self.REGISTRY_SHA)
        self.assertEqual(
            hashlib.sha256(YCFL_SCORING_PANEL.read_bytes()).hexdigest(),
            runner.PANEL_SHA256)
        self.assertEqual(
            hashlib.sha256(YCFL_GRANT_TEMPLATE.read_bytes()).hexdigest(),
            self.GRANT_TEMPLATE_SHA)
        self.assertEqual(
            hashlib.sha256(YCFL_SCHEDULING_PANEL.read_bytes()).hexdigest(),
            self.SCHEDULING_PANEL_SHA)
        registry = json.loads(YCFL_PUBLICATION_REGISTRY.read_text())
        self.assertEqual(registry["inputs"]["real"], ONE_CASE_MANIFEST)
        self.assertIs(pub.verify_publication_registry(registry), registry)
        deliveries, files = pub.load_deliveries(YCFL_PUBLICATION_ROOT)
        self.assertEqual(set(deliveries), {"real"})
        self.assertEqual(files["receipt_files"]["R001"],
                         "5672e4984bca3a394be1baa2a130211a084905a86aa6a67f98e823dcf21185de")

        proof = pub.publish_remap_receipts(
            site=self.site, root=YCFL_PUBLICATION_ROOT,
            registry=YCFL_PUBLICATION_REGISTRY)
        self.assertEqual(proof["status"], "published")
        self.assertEqual(proof["registry_file_sha256"], self.REGISTRY_SHA)
        self.assertEqual(proof["case_count"], 1)
        site_build.validate_public_site(self.site)
        again = pub.publish_remap_receipts(
            site=self.site, root=YCFL_PUBLICATION_ROOT,
            registry=YCFL_PUBLICATION_REGISTRY)
        self.assertEqual(again["status"], "unchanged")

        # The scheduling registry is a different artifact with a different
        # cohort manifest; it must never be used as a publication registry.
        scheduling = json.loads(COORDINATOR_REGISTRY.read_text())
        with self.assertRaisesRegex(ValueError, "different cohort manifest"):
            pub.publish_remap_receipts(
                site=self.site, root=YCFL_PUBLICATION_ROOT,
                registry=scheduling)

    def test_coordinator_grant_accepts_only_frozen_scoring_panel(self):
        from assembler_bench import px_remap_dispatch as dispatch
        grant = json.loads(YCFL_GRANT_TEMPLATE.read_text())
        grant.update({
            "panel_path": str(YCFL_SCORING_PANEL),
            "panel_sha256": runner.PANEL_SHA256,
            "expires_at_utc": 2000,
            "aliases": ["R001"],
            "cohorts": ["physical", "synthetic"],
        })
        config = dispatch.cli.ReadinessConfig(
            storage_conf=self.stage / "storage.conf")
        config.storage_conf.write_text(
            "[storage]\ngraphroot = '/tmp/px-store'\n"
            "runroot = '/tmp/px-run'\n")
        path = self.stage / "remap-grant.json"
        path.write_text(json.dumps(grant))
        service = dispatch.RemapDispatch(
            self.stage, grant_path=path, config=config, clock=lambda: 1000.0)
        operator, panel, expires = service._grant("R001")
        self.assertEqual(panel, YCFL_SCORING_PANEL)
        self.assertEqual(expires, 2000)
        self.assertEqual(operator, grant["operator"])

        grant["panel_path"] = str(YCFL_SCHEDULING_PANEL)
        grant["panel_sha256"] = self.SCHEDULING_PANEL_SHA
        path.write_text(json.dumps(grant))
        with self.assertRaisesRegex(ValueError, "frozen scoring panel"):
            service._grant("R001")


class IncrementalDistinctRunPublicationTests(unittest.TestCase):
    """Distinct attempt IDs must publish incrementally without changing old rows."""

    def _delivery(self, root, cohort, alias, token, manifest, status="measured"):
        case = make_cases(root / token / cohort, cohort, [alias])[0]
        stamp = f"20261127T1200{token[-2:]}Z"
        plan = runner.plan_case(case, manifest, stamp=stamp, token=token)
        receipt = (measured_receipt(plan) if status == "measured"
                   else runner.build_receipt(
                       plan, status=status, failure_reason=f"typed-{status}"))
        return {"run_id": plan["run_id"], "receipts": [receipt], "plans": [plan]}

    def test_incremental_distinct_attempt_ids_preserve_old_cases(self):
        with tempfile.TemporaryDirectory(prefix="remap-incr-") as td:
            root = Path(td)
            real_cases = [make_cases(root / "shared/real", "real", [a])[0]
                          for a in ("R001", "R002", "R003")]
            synth_cases = [make_cases(root / "shared/synthetic", "synthetic", ["H001"])[0]]
            real_manifest = runner.input_manifest(real_cases)
            synth_manifest = runner.input_manifest(synth_cases)
            d1 = self._delivery(root, "real", "R001", "token01", real_manifest)
            d2 = self._delivery(root, "real", "R002", "token02", real_manifest)
            d3 = self._delivery(root, "real", "R003", "token03", real_manifest)
            dh = self._delivery(root, "synthetic", "H001", "token04", synth_manifest)
            report = make_public_report({"real": d1, "synthetic": dh})
            for alias in ("R002", "R003"):
                report["runs"][0]["samples"].append({
                    "alias": alias, "score": {}, "seconds": {},
                    "diagnostics": {}, "failures": [], "outcome": "success"})
                report["runs"][0]["expected_sample_count"] += 1
                report["runs"][0]["sample_count"] += 1
            registry = make_registry({"real": d1, "synthetic": dh})
            registry["inputs"]["real"] = real_manifest
            registry["inputs"]["synthetic"] = synth_manifest

            merged = copy.deepcopy(report)
            r001_digest = None
            for step, subset in enumerate([
                    {"real": [d1]},
                    {"real": [d1, d2]},
                    {"real": [d1, d2, d3]},
                    {"real": [d1, d2, d3], "synthetic": [dh]}], start=1):
                artifact = pub.build_cohort_publication(
                    report=merged, registry=registry, deliveries=subset)
                merged = artifact["report"]
                self.assertTrue(artifact["invariance_proven"])
                self.assertTrue(artifact["psi_unchanged"])
                real_run = next(r for r in merged["runs"] if r["cohort"] == "real")
                r001 = next(s for s in real_run["samples"] if s["alias"] == "R001")
                digest = hashlib.sha256(json.dumps(
                    r001, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                if r001_digest is None:
                    r001_digest = digest
                    self.assertEqual(r001["score"][runner.TOOL_ID], 12.5)
                else:
                    self.assertEqual(digest, r001_digest,
                                     "R001 changed at incremental step %s" % step)
            real_run = next(r for r in merged["runs"] if r["cohort"] == "real")
            self.assertEqual(real_run["samples"][0]["score"][runner.TOOL_ID], 12.5)
            self.assertEqual(real_run["samples"][1]["score"][runner.TOOL_ID], 12.5)
            self.assertEqual(real_run["samples"][2]["score"][runner.TOOL_ID], 12.5)
            synth_run = next(r for r in merged["runs"] if r["cohort"] == "synthetic")
            self.assertEqual(synth_run["samples"][0]["score"][runner.TOOL_ID], 12.5)


if __name__ == "__main__":
    unittest.main()
