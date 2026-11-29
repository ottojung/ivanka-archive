"""Hermetic tests for offline measured-pilot publication preparation."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from assembler_bench import public_view
from assembler_bench import remap_cohort_publication as cohort_pub
from assembler_bench import remap_pilot_publication as pub
from assembler_bench import remap_runner as runner

from test_remap_cohort_publication import (make_delivery, make_registry,
                                           make_report)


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
        evidence = {"schema": public_view.EVIDENCE_SCHEMA, "assemblers": [
            {"id": runner.TOOL_ID, "cases": []}]}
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
