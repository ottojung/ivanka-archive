"""Qualification invariance readback for the diagnostic remap comparator.

The same public report is compared in three states: no remap rows, measured
remap rows, and failed/unavailable remap rows. Every decision-bearing field
and the full PSI certificate must be byte-identical in all three states; only
additive diagnostic display may differ. No execution, site write or receipt
mutation occurs here.
"""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from assembler_bench import remap_cohort_publication as pub
from assembler_bench import remap_diagnostic as display
from assembler_bench import remap_runner as runner
from assembler_bench import site_build

from benchmarks.test_remap_cohort_publication import (
    make_delivery, make_registry, make_report as make_public_report)

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "bench"
GENUINE_RECEIPT = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r001-publication-root-20261130/"
    "remap/receipts/R001.json")
GENUINE_PLAN = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r001-publication-root-20261130/"
    "remap/attempts/remap015ycf/plan.json")
PUBLICATION_REGISTRY = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r001-publication-registry-20261130.json")
ONE_CASE_MANIFEST = (
    "0458bf5e59daf575203594355fac7a5f81f27a07ef80c61e43121dd201074ca8")


class QualificationInvarianceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="remap-invariance-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.deliveries = {}
        self.deliveries["real"], _ = make_delivery(
            self.root / "real", "real", ["R001", "R002"],
            ["measured", "measured"])
        self.deliveries["synthetic"], _ = make_delivery(
            self.root / "synthetic", "synthetic", ["H001", "H002"],
            ["measured", "measured"])
        self.failed = copy.deepcopy(self.deliveries)
        for cohort in self.failed:
            for index, receipt in enumerate(self.failed[cohort]["receipts"]):
                status = "failed" if index % 2 == 0 else "unavailable"
                replacement = runner.build_receipt(
                    self.deliveries[cohort]["plans"][index], status=status,
                    failure_reason=f"typed-{status}")
                self.failed[cohort]["receipts"][index] = replacement

    def _artifact(self, deliveries=None):
        report = make_public_report(self.deliveries)
        if deliveries is None:
            return report, report
        artifact = pub.build_cohort_publication(
            report=copy.deepcopy(report),
            registry=make_registry(deliveries), deliveries=deliveries)
        return report, artifact["report"]

    def test_decision_view_and_psi_identical_absent_present_failed(self):
        absent, _ = self._artifact()
        present, with_rows = self._artifact(self.deliveries)
        failed, with_failures = self._artifact(self.failed)
        digests = {name: pub._digest(pub._decision_view(report))
                   for name, report in (
                       ("absent", absent), ("present", present),
                       ("failed", failed))}
        self.assertEqual(len(set(digests.values())), 1, digests)
        self.assertEqual(absent.get("psi"), present.get("psi"))
        self.assertEqual(absent.get("psi"), failed.get("psi"))
        # The merged reports keep the same decision digest as their inputs.
        self.assertEqual(pub._digest(pub._decision_view(with_rows)),
                         digests["present"])
        self.assertEqual(pub._digest(pub._decision_view(with_failures)),
                         digests["failed"])

    def test_failed_rows_are_diagnostic_only_and_never_scored(self):
        _, report = self._artifact(self.failed)
        for run in report["runs"]:
            methods = [item for item in run.get("measurement_deliveries", [])
                       if item.get("id") == runner.TOOL_ID]
            self.assertEqual(len(methods), 1)
            for sample in run["samples"]:
                arm = sample["diagnostics"][runner.TOOL_ID]
                for key in runner.NA_METRICS:
                    self.assertIsNone(arm[key])
                self.assertIsNone(sample["score"].get(runner.TOOL_ID))
        self.assertEqual(display.validate_display_contract(report), 2)

    def test_present_rows_are_additive_and_do_not_change_other_arms(self):
        absent, _ = self._artifact()
        _, present_report = self._artifact(self.deliveries)
        for old, new in zip(absent["runs"], present_report["runs"]):
            self.assertEqual(old["tools"] + [runner.TOOL_ID], new["tools"])
            for before, after in zip(old["samples"], new["samples"]):
                for tool in old["tools"]:
                    self.assertEqual(before["score"].get(tool),
                                     after["score"].get(tool))
                    self.assertEqual(before["seconds"].get(tool),
                                     after["seconds"].get(tool))
        self.assertEqual(
            pub._digest(pub._decision_view(present_report)),
            pub._digest(pub._decision_view(absent)))

    def test_evidence_document_is_never_mutated_by_readback(self):
        report = make_public_report(self.deliveries)
        evidence = {"schema": display.ROWS_SCHEMA, "assemblers": []}
        before = copy.deepcopy(evidence)
        pub.build_cohort_publication(
            report=copy.deepcopy(report),
            registry=make_registry(self.deliveries),
            deliveries=self.deliveries)
        self.assertEqual(evidence, before)


@unittest.skipUnless(
    SITE.is_dir() and GENUINE_RECEIPT.is_file() and GENUINE_PLAN.is_file()
    and PUBLICATION_REGISTRY.is_file(),
    "genuine physical and synthetic publication evidence not present")
class OneShotPublicationTests(unittest.TestCase):
    """One automatic invocation folds both physical and synthetic arms."""

    def test_single_publication_reads_both_cohorts(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="remap-one-shot-")
        self.addCleanup(self.tmp.cleanup)
        stage = Path(self.tmp.name)
        site = stage / "bench"
        shutil.copytree(SITE, site)
        root = stage / "root"
        physical = root / "remap" / "receipts"
        physical.mkdir(parents=True)
        plan_dir = root / "remap" / "attempts" / "R001"
        plan_dir.mkdir(parents=True)
        shutil.copyfile(GENUINE_RECEIPT, physical / "R001.json")
        shutil.copyfile(GENUINE_PLAN, plan_dir / "plan.json")
        synthetic, _ = make_delivery(
            root / "synthetic", "synthetic", ["H001"], ["measured"])
        (physical / "H001.json").write_text(json.dumps(
            synthetic["receipts"][0], sort_keys=True, indent=2) + "\n")
        hplan = root / "remap" / "attempts" / "H001"
        hplan.mkdir(parents=True)
        (hplan / "plan.json").write_text(json.dumps(
            synthetic["plans"][0], sort_keys=True, indent=2) + "\n")

        registry = json.loads(PUBLICATION_REGISTRY.read_text())
        registry["inputs"] = {
            "real": ONE_CASE_MANIFEST,
            "synthetic": synthetic["plans"][0]["inputs"][
                "canonical_manifest_sha256"]}
        registry_path = stage / "registry.json"
        registry_path.write_text(
            json.dumps(registry, sort_keys=True, indent=2) + "\n")

        runs_path = site / "data" / "runs.json"
        evidence_bytes = (site / "data/assembler-evidence.json").read_bytes()
        before = json.loads(runs_path.read_bytes())
        before_view = pub._digest(pub._decision_view(before))

        proof = pub.publish_remap_receipts(
            site=site, root=root, registry=registry_path)
        self.assertEqual(proof["status"], "published")
        self.assertEqual(proof["case_count"], 2)
        self.assertEqual([entry["cohort"] for entry in proof["cohorts"]],
                         ["real", "synthetic"])
        self.assertEqual(
            set(proof["files"]["receipt_files"]), {"R001", "H001"})
        self.assertEqual(proof["qualification_view_digest"], before_view)

        after = json.loads(runs_path.read_bytes())
        self.assertEqual(
            (site / "data/assembler-evidence.json").read_bytes(),
            evidence_bytes)
        self.assertEqual(pub._digest(pub._decision_view(after)), before_view)
        for run in after["runs"]:
            if run["cohort"] not in ("real", "synthetic", "combined"):
                continue
            methods = [item for item in run.get("measurement_deliveries", [])
                       if item.get("id") == runner.TOOL_ID]
            expected = (["real", "synthetic"] if run["cohort"] == "combined"
                        else [run["cohort"]])
            self.assertEqual(sorted(item["cohort"] for item in methods),
                             expected)
        site_build.validate_public_site(site)
        again = pub.publish_remap_receipts(
            site=site, root=root, registry=registry_path)
        self.assertEqual(again["status"], "unchanged")


if __name__ == "__main__":
    unittest.main()
