"""Hermetic tests for offline measured-pilot publication preparation."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from assembler_bench import current_inputs
from assembler_bench import current_validation_v2
from assembler_bench import public_view
from assembler_bench import remap_cohort_publication as cohort_pub
from assembler_bench import remap_guarded_exec as gexec
from assembler_bench import remap_legacy_archive as legacy
from assembler_bench import remap_pilot_publication as pub
from assembler_bench import remap_runner as runner

from test_remap_cohort_publication import (make_delivery, make_registry,
                                           make_report)


def case_sha(case):
    return case.get("receipt_sha256") or case.get("original_receipt_sha256")


def _fixture_case(receipt, plan, root, cohort):
    """Derive an evidence case from a real hermetic fixture delivery."""
    timing_file = root / f"timing-{cohort}.json"
    timing_file.write_text(json.dumps({
        "exit_code": 0, "seconds": receipt["seconds"],
        "timing_origin": "micall_in_container_monotonic_v1"}))
    signed = json.loads(json.dumps(receipt))
    signed["diagnostics"]["timing_sha256"] = hashlib.sha256(
        timing_file.read_bytes()).hexdigest()
    signed["receipt_sha256"] = runner.digest({
        key: value for key, value in signed.items()
        if key != "receipt_sha256"})
    manifest = (current_inputs.PHYSICAL_MANIFEST if cohort == "real"
                else current_validation_v2.V6_COHORT_SHA)
    binding = {
        "original_manifest_sha256": gexec.ORIGINAL_MANIFEST_SHA256,
        "read_sha256": plan["inputs"]["read_sha256"],
        "source_verified": True,
    }
    binding["physical_manifest_sha256" if cohort == "real"
            else "synthetic_cohort_sha256"] = manifest
    return pub.evidence_case(signed, binding, timing_file)


class MeasuredPilotPublicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.site = root / "site"
        self.site.mkdir()
        delivery, _ = make_delivery(root / "delivery", "real", ["R001"],
                                    ["measured"])
        synthetic, _ = make_delivery(root / "synthetic", "synthetic", ["H001"],
                                     ["measured"])
        self.delivery = delivery
        self.synthetic = synthetic
        self.receipt = delivery["receipts"][0]
        self.plan = delivery["plans"][0]
        report = make_report({"real": delivery, "synthetic": synthetic})
        # Normalize the report shape with an unrelated synthetic delivery so
        # the real R001 row is still absent but a redelivery is a no-op.
        report = cohort_pub.build_cohort_publication(
            report=report,
            registry=make_registry({"real": delivery,
                                    "synthetic": synthetic}),
            deliveries={"synthetic": {
                "run_id": synthetic["run_id"],
                "receipts": synthetic["receipts"],
                "plans": synthetic["plans"]}})["report"]
        (self.site / "runs.json").write_text(
            json.dumps(report, sort_keys=True) + "\n")
        roster = ["iva", "ivanka", runner.TOOL_ID]
        evidence = {"schema": public_view.EVIDENCE_SCHEMA, "assemblers": [
            {"id": runner.TOOL_ID, "name": "MiCall remap", "status": "pending",
             "cases": []}],
            "cohorts": {cohort: {"assemblers": list(roster)}
                        for cohort in ("real", "synthetic", "combined")}}
        (self.site / "assembler-evidence.json").write_text(
            json.dumps(evidence, sort_keys=True) + "\n")
        self.before = {name: (self.site / name).read_bytes() for name in
                       pub.PUBLISHED_NAMES}

    def prepare(self, **overrides):
        kwargs = {"site_data": self.site, "receipts": [self.receipt],
                  "plans": [self.plan], "run_id": self.delivery["run_id"]}
        kwargs.update(overrides)
        return pub.prepare(**kwargs)

    def test_measured_receipt_prepares_without_writing_site_data(self):
        artifact = self.prepare()
        self.assertFalse(artifact["published_here"])
        self.assertFalse(artifact["executed_here"])
        self.assertEqual(artifact["qualification_claim"], "NONE")
        self.assertTrue(artifact["proof"]["invariance_proven"])
        self.assertTrue(artifact["proof"]["psi_unchanged"])
        self.assertEqual(artifact["proof"]["case_count"], 1)
        for name, original in self.before.items():
            self.assertEqual((self.site / name).read_bytes(), original)
        real = next(run for run in artifact["report"]["runs"]
                    if run["cohort"] == "real")
        sample = next(s for s in real["samples"] if s["alias"] == "R001")
        self.assertIn(runner.TOOL_ID, real["tools"])
        self.assertIsNotNone(sample["score"][runner.TOOL_ID])
        self.assertNotIn(runner.TOOL_ID, sample.get("failures", []))

    def test_tampered_receipt_digest_fails_closed(self):
        tampered = json.loads(json.dumps(self.receipt))
        tampered["score"] = 999.0
        with self.assertRaisesRegex(ValueError, "receipt digest drift"):
            self.prepare(receipts=[tampered])

    def test_non_measured_receipt_fails_closed(self):
        failed = json.loads(json.dumps(self.receipt))
        failed["status"] = "failed"
        failed["receipt_sha256"] = runner.digest({
            key: value for key, value in failed.items()
            if key != "receipt_sha256"})
        with self.assertRaisesRegex(ValueError, "genuine measured"):
            self.prepare(receipts=[failed])

    def test_mounted_truth_fails_closed(self):
        changed = json.loads(json.dumps(self.receipt))
        changed["reference"]["truth_mounted"] = True
        changed["receipt_sha256"] = runner.digest({
            key: value for key, value in changed.items()
            if key != "receipt_sha256"})
        with self.assertRaisesRegex(ValueError, "truth or panel"):
            self.prepare(receipts=[changed])

    def test_non_remap_view_is_stable_and_drops_only_remap(self):
        report = pub._load(self.site / "runs.json")
        view = pub.non_remap_view(report)
        self.assertEqual(pub.digest(view), pub.digest(pub.non_remap_view(view)))
        for run in view["runs"]:
            self.assertNotIn(runner.TOOL_ID, run["tools"])
            for sample in run["samples"]:
                self.assertNotIn(runner.TOOL_ID, sample["score"])

    def test_physical_and_synthetic_fixture_cases_regenerate(self):
        """Both real and synthetic fixture deliveries join from evidence."""
        root = Path(self.tmp.name)
        physical = _fixture_case(self.receipt, self.plan, root, "real")
        synthetic = _fixture_case(self.synthetic["receipts"][0],
                                  self.synthetic["plans"][0], root, "synthetic")
        self.assertEqual(physical["score_origin"],
                         public_view.PHYSICAL_SCORE)
        self.assertEqual(synthetic["score_origin"],
                         public_view.SYNTHETIC_SCORE)
        self.assertEqual(synthetic["canonical_manifest_sha256"],
                         current_validation_v2.V6_COHORT_SHA)
        evidence = json.loads((self.site / "assembler-evidence.json")
                              .read_bytes())
        report = pub._load(self.site / "runs.json")
        evidence = pub._with_evidence_case(evidence, physical)
        evidence = pub._with_evidence_case(evidence, synthetic)
        pub._bind_timing_evidence(report, physical)
        pub._bind_timing_evidence(report, synthetic)
        generated, joined = public_view.merge_evidence(report, evidence)
        expected = {
            ("real", "R001"): physical["score"],
            ("synthetic", "H001"): synthetic["score"],
        }
        for (cohort, alias), score in expected.items():
            run = next(item for item in generated["runs"]
                       if item["cohort"] == cohort)
            sample = next(item for item in run["samples"]
                          if item["alias"] == alias)
            self.assertEqual(sample["score"][runner.TOOL_ID], score)
            self.assertEqual(sample["seconds"][runner.TOOL_ID],
                physical["runtime_seconds"] if cohort == "real"
                else synthetic["runtime_seconds"])
            self.assertEqual(sample["measurement_evidence"][runner.TOOL_ID][
                "receipt_sha256"], case_sha(physical if cohort == "real"
                                            else synthetic))
        again, joined_again = public_view.merge_evidence(generated, evidence)
        self.assertEqual(again, generated)
        self.assertEqual(joined_again, [])
        # Normalization adds only status and canonical receipt linkage.
        normalized, normalized_report = pub.normalize_published_remap(
            evidence, generated)
        entry = next(item for item in normalized["assemblers"]
                     if item["id"] == runner.TOOL_ID)
        self.assertEqual(entry["status"], "measured")
        for case in entry["cases"]:
            canonical = (case.get("original_receipt_sha256")
                         or case.get("receipt_sha256"))
            self.assertEqual(case["receipt_sha256"], canonical)
            self.assertEqual(case["score"],
                             physical["score"] if case["cohort"] == "real"
                             else synthetic["score"])
        self.assertEqual(pub.digest(pub.non_remap_view(normalized_report)),
                         pub.digest(pub.non_remap_view(generated)))

    def test_legacy_receipt_is_never_canonicalized(self):
        stale = {"id": runner.TOOL_ID, "status": "measured", "cases": [{
            "canonical_alias": "R001", "cohort": "real", "outcome": "success",
            "score": legacy.LEGACY_SCORE, "runtime_seconds":
                legacy.LEGACY_SECONDS, "original_receipt_sha256":
                legacy.LEGACY_RECEIPT_SHA256, "recovery_record_sha256":
                legacy.LEGACY_RECOVERY_SHA256, "image_sha256":
                legacy.LEGACY_IMAGE_ID, "source_commit":
                legacy.LEGACY_SOURCE_COMMIT}]}
        evidence = {"assemblers": [stale], "cohorts": {}}
        report = {"runs": [], "psi": {}}
        normalized, _ = pub.normalize_published_remap(evidence, report)
        case = normalized["assemblers"][0]["cases"][0]
        self.assertNotIn("receipt_sha256", case)

    def test_tampered_timing_fails_closed(self):
        timing_file = Path(self.tmp.name) / "bad-timing.json"
        timing_file.write_text(json.dumps({
            "exit_code": 1, "seconds": self.receipt["seconds"],
            "timing_origin": "micall_in_container_monotonic_v1"}))
        binding = {"original_manifest_sha256": "0" * 64,
                   "physical_manifest_sha256": "0" * 64,
                   "read_sha256": {}, "source_verified": True}
        with self.assertRaisesRegex(ValueError, "timing record"):
            pub.evidence_case(self.receipt, binding, timing_file)

    def test_cli_refuses_output_inside_site_data(self):
        with self.assertRaisesRegex(ValueError, "inside site data"):
            pub.main(["--site-data", str(self.site),
                      "--receipt", str(Path(self.tmp.name) / "r.json"),
                      "--plan", str(Path(self.tmp.name) / "p.json"),
                      "--run-id", self.delivery["run_id"],
                      "--output", str(self.site / "artifact.json")])

    def test_cli_writes_only_the_artifact(self):
        (Path(self.tmp.name) / "r.json").write_text(
            json.dumps(self.receipt))
        (Path(self.tmp.name) / "p.json").write_text(json.dumps(self.plan))
        output = Path(self.tmp.name) / "artifact.json"
        pub.main(["--site-data", str(self.site),
                  "--receipt", str(Path(self.tmp.name) / "r.json"),
                  "--plan", str(Path(self.tmp.name) / "p.json"),
                  "--run-id", self.delivery["run_id"],
                  "--output", str(output)])
        self.assertTrue(output.is_file())
        artifact = json.loads(output.read_bytes())
        self.assertEqual(pub.digest(artifact), hashlib.sha256(
            json.dumps(artifact, sort_keys=True,
                       separators=(",", ":")).encode()).hexdigest())
        for name, original in self.before.items():
            self.assertEqual((self.site / name).read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
