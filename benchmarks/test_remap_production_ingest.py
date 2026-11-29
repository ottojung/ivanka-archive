"""Production ingestion of scheduler-bound remap receipts into public evidence."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from assembler_bench import remap_diagnostic as display
from assembler_bench import remap_production_ingest as ingest
from assembler_bench import remap_runner as runner
from assembler_bench import px_timing_semantics as timing
from assembler_bench.current_inputs import PANEL, PHYSICAL_MANIFEST
from assembler_bench.public_view import EVIDENCE_SCHEMA


def timing_fields(seconds):
    """Seal a genuine in-container clock record as a receipt-bound proof."""
    blob = json.dumps({"timing_origin": timing.ORIGIN, "exit_code": 0,
                       "seconds": seconds}, sort_keys=True).encode()
    parsed = timing.parse_clock(blob)
    if parsed is None:
        raise ValueError("invalid timing fixture")
    return parsed[1]


def receipt(alias, *, status="measured", score=12.5, seconds=30.0,
            reason=None, cohort="real", proof=True, proof_in_diagnostics=True,
            timing_label=False):
    reads = {"R1": "1" * 64, "R2": "2" * 64}
    canonical = alias.replace("PX-", "", 1)
    value = {
        "schema": runner.RECEIPT_SCHEMA,
        "alias": alias,
        "cohort": cohort,
        "run_id": "remap-" + canonical.lower() + "-ingest-fixture",
        "status": status,
        "de_novo": False,
        "qualification_claim": "NONE",
        "inputs": {
            "canonical_manifest_sha256": runner.digest(
                sorted([(canonical, reads["R1"], reads["R2"])])),
            "paired_input_sha256": runner.digest(reads),
            "read_sha256": reads,
        },
        "image": {"id": runner.IMAGE_ID, "digest": runner.IMAGE_DIGEST,
                  "rebuilt": False},
        "source": {"commit": runner.SOURCE_COMMIT},
        "reference": {"panel_sha256": PANEL,
                      "panel_role": "post_hoc_scoring_panel_only_never_mounted",
                      "truth_mounted": False},
        "outputs": {"conseq_csv_sha256": "3" * 64,
                    "unstitched_contigs": "not-applicable"},
        "diagnostics": {
            "peak_ram_method": "container_process_tree_sampled_rss",
            "peak_ram_method_version": "ivanka.px.whole-container-rss.v2",
            "peak_ram_scope": "whole_container_process_tree",
            "peak_ram_observed_mib": 77.5,
            "log_observation": {"terminal": True, "reason": None},
        },
        "unavailable": ["final_contig_count", "unstitched_contig_count"],
        "score": score if status == "measured" else None,
        "seconds": seconds if status == "measured" else None,
        "failure_reason": reason,
    }
    if status == "measured" and proof:
        fields = timing_fields(seconds)
        if proof_in_diagnostics:
            value["diagnostics"].update(fields)
        else:
            value.update(fields)
    if timing_label:
        # A differently named digest plus an origin label is not a proof.
        value["diagnostics"]["timing_origin"] = timing.ORIGIN
        value["diagnostics"]["timing_sha256"] = "9" * 64
    value["receipt_sha256"] = runner.digest(value)
    return value


class ProductionIngestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ingest.REMAP_RECEIPT_DIR).mkdir(parents=True)
        registry = {"schema": display.REGISTRY_SCHEMA,
                    "tool_id": display.TOOL_ID, "label": display.LABEL,
                    "method_kind": display.METHOD_KIND, "de_novo": False,
                    "invocation": "micall analyze sample --all_projects",
                    "image": {"sha256": runner.IMAGE_ID,
                              "reuse": "frozen-clinical-base"},
                    "source_commit": runner.SOURCE_COMMIT,
                    "frozen_master_commit": runner.SOURCE_COMMIT,
                    "reference_panel_sha256": PANEL,
                    "inputs": {"real": PHYSICAL_MANIFEST},
                    "guard": {"max_wall_seconds": 2400,
                              "max_rss_bytes": 4_000_000_000,
                              "cpu_allocation": 2,
                              "exclusive_execution_slot": True,
                              "kernel_enforcement": False,
                              "minimum_free_bytes": 32 * 1024 ** 3},
                    "acceptance_effect": "none", "enabled": True}
        (self.root / ingest.REMAP_REGISTRY_NAME).write_text(
            json.dumps(registry, sort_keys=True))
        self.registry = registry
        self.evidence = {
            "schema": EVIDENCE_SCHEMA,
            "assemblers": [
                {"id": display.TOOL_ID, "name": display.LABEL,
                 "status": "measured", "provenance": {}, "cases": [{
                     "canonical_alias": "R001", "cohort": "real",
                     "canonical_manifest_sha256": PHYSICAL_MANIFEST,
                     "paired_input_sha256": "a" * 64,
                     "read_sha256": {"R1": "b" * 64, "R2": "c" * 64},
                     "reference_panel_sha256": PANEL,
                     "score_origin": "micall_final_max_reference_panel_v1",
                     "binding_receipts": 3, "launcher_seconds": None,
                     "score": 1005.0, "outcome": "success",
                     "runtime_seconds": 599.944011035,
                     "timing_origin": timing.ORIGIN,
                     "timing_method_version": timing.METHOD_VERSION,
                     "timer_source_sha256": timing.TIMER_SOURCE_SHA256,
                     "timing_file_sha256": "f" * 64,
                     "recovery_record_sha256": "d" * 64,
                     "original_receipt_sha256": "e" * 64,
                 }]},
            ],
            "cohorts": {"real": {"assemblers": [display.TOOL_ID]},
                        "synthetic": {"assemblers": [display.TOOL_ID]},
                        "combined": {"union_of": ["real", "synthetic"]}},
        }
        self.addCleanup(self.tmp.cleanup)

    def _write(self, value):
        name = value["alias"] + ".json"
        path = self.root / ingest.REMAP_RECEIPT_DIR / name
        path.write_text(json.dumps(value, sort_keys=True))
        return path

    def _ingest(self, evidence=None):
        return ingest.ingest_remap_receipts(
            root=self.root, evidence=self.evidence if evidence is None else evidence,
            registry=self.registry)

    def test_canonical_alias_measured_receipt_is_ingested(self):
        """PR604 arms publish canonical R### aliases, not PX- prefixed ones."""
        value = receipt("R002")
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("added", "R002"), changes)
        self.assertNotIn(("deferred", "R002"), changes)
        cases = {c["canonical_alias"]: c
                 for c in updated["assemblers"][0]["cases"]}
        self.assertIn("R002", cases)
        self.assertEqual(cases["R002"]["score"], 12.5)
        self.assertEqual(cases["R002"]["original_receipt_sha256"],
                         value["receipt_sha256"])

    def test_legacy_px_prefixed_alias_is_still_normalized(self):
        self._write(receipt("PX-R003"))
        updated, changes = self._ingest()
        self.assertIn(("added", "R003"), changes)
        aliases = {c["canonical_alias"] for c in
                   updated["assemblers"][0]["cases"]}
        self.assertIn("R003", aliases)

    def test_admits_authentic_measured_and_failed_cases(self):
        self._write(receipt("R002"))
        self._write(receipt("R003", status="failed", score=None,
                            seconds=None, reason="no_final_max"))
        updated, changes = self._ingest()
        self.assertIn(("added", "R002"), changes)
        self.assertIn(("added", "R003"), changes)
        cases = {c["canonical_alias"]: c
                 for c in updated["assemblers"][0]["cases"]}
        self.assertEqual(cases["R002"]["score"], 12.5)
        self.assertEqual(cases["R002"]["runtime_seconds"], 30.0)
        self.assertEqual(cases["R003"]["outcome"], "failure")
        self.assertNotIn("final_max_path_retained", json.dumps(updated))
        self.assertNotIn("/workspace/", json.dumps(updated))

    def test_idempotent_and_preserves_recovered_r001(self):
        self._write(receipt("R001", score=0.0))
        self._write(receipt("R002"))
        once, first = self._ingest()
        twice, second = self._ingest(once)
        self.assertEqual(once, twice)
        self.assertEqual(second, [("preserved", "R001"), ("unchanged", "R002")])
        r001 = [c for c in twice["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R001"][0]
        self.assertEqual(r001["score"], 1005.0)
        self.assertEqual(r001["recovery_record_sha256"], "d" * 64)

    def test_no_timing_proof_defers_measured_case(self):
        """Bare seconds and a fabricated hash never publish a measured case."""
        bare = receipt("R002", proof=False)
        self._write(bare)
        updated, changes = self._ingest()
        self.assertEqual(changes, [("deferred", "R002")])
        self.assertEqual(updated["assemblers"][0]["cases"],
                         self.evidence["assemblers"][0]["cases"])
        self.assertEqual(updated, self.evidence)
        self.assertFalse(timing.attested(bare))
        emitted = json.dumps(updated)
        self.assertNotIn("runtime_seconds\": 30.0", emitted)
        self.assertNotIn("timing_file_sha256\": \"222d132b", emitted)

    def test_partial_timing_labels_never_attest(self):
        """timing_sha256 plus an origin label is not the pinned proof."""
        self._write(receipt("R002", proof=False, timing_label=True))
        updated, changes = self._ingest()
        self.assertEqual(changes, [("deferred", "R002")])
        self.assertEqual(len(updated["assemblers"][0]["cases"]), 1)

    def test_genuine_timing_proof_forwards_authentic_fields(self):
        seconds = 599.944011035
        proof = timing_fields(seconds)
        value = receipt("R002", seconds=seconds)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("added", "R002"), changes)
        case = [c for c in updated["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R002"][0]
        self.assertEqual(case["runtime_seconds"], seconds)
        self.assertTrue(timing.attested(case))
        self.assertEqual(timing.comparable_seconds(case), seconds)
        for key in timing.PROOF_KEYS:
            self.assertEqual(case[key], proof[key])
        self.assertIsNone(case["launcher_seconds"])

    def test_top_level_timing_proof_is_accepted(self):
        value = receipt("R002", seconds=41.0, proof_in_diagnostics=False)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("added", "R002"), changes)
        case = [c for c in updated["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R002"][0]
        self.assertEqual(case["runtime_seconds"], 41.0)
        self.assertTrue(timing.attested(case))

    def test_infrastructure_failure_never_terminalizes_a_case(self):
        self._write(receipt("R004", status="failed", score=None,
                            seconds=None, reason="missing_exit_status"))
        updated, changes = self._ingest()
        aliases = {c["canonical_alias"] for c in
                   updated["assemblers"][0]["cases"]}
        self.assertNotIn("R004", aliases)
        self.assertTrue(any(c[0] == "deferred" for c in changes))

    def test_tampered_read_pair_is_not_admitted(self):
        value = receipt("R002")
        value["inputs"]["read_sha256"]["R1"] = "9" * 64
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, _ = self._ingest()
        aliases = {c["canonical_alias"] for c in
                   updated["assemblers"][0]["cases"]}
        self.assertNotIn("R002", aliases)

    def test_publisher_ingest_wires_remap_automatically(self):
        from assembler_bench import px_cohort_ingest
        self._write(receipt("R002"))
        receipts = self.root / "receipts"
        receipts.mkdir(exist_ok=True)
        dummy = receipts / "dummy.json"
        dummy.write_text('{"tool_id":"unrelated"}')
        (receipts / "index.json").write_text(json.dumps({
            "schema": "ivanka.px.case.receipt-index.v1",
            "entries": {"dummy": hashlib.sha256(dummy.read_bytes()).hexdigest()}}))
        report = {
            "schema": "ivanka.assembler-bench.public.v1",
            "runs": [{
                "id": "fixture-real", "cohort": "real",
                "tools": [display.TOOL_ID],
                "roster": [{"id": display.TOOL_ID, "name": display.LABEL,
                            "status": "measured", "provenance": {},
                            "cases": []}],
                "samples": [{"alias": "R001",
                             "score": {display.TOOL_ID: 1005.0},
                             "seconds": {display.TOOL_ID: 599.944011035},
                             "diagnostics": {}, "failures": []}],
                "expected_sample_count": 1, "sample_count": 1,
                "tool_progress": {}, "psi": {}, "dominance_matrix": {},
            }],
        }
        updated, merged, added, joined = px_cohort_ingest.ingest(
            report, self.evidence, self.root, real_data=self.root / "source")
        aliases = {c["canonical_alias"] for c in
                   updated["assemblers"][0]["cases"]}
        self.assertIn("R002", aliases)
        self.assertTrue(any("micall-remap" in item for item in added))
        self.assertNotIn("/workspace/", json.dumps(merged))

    def test_measured_supersedes_failed_only_with_prior_receipt(self):
        self._write(receipt("R002", status="failed", score=None,
                            seconds=None, reason="no_final_max"))
        first, _ = self._ingest()
        self._write(receipt("R002", score=12.5))
        second, changes = self._ingest(first)
        self.assertIn(("measured", "R002"), changes)
        case = [c for c in second["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R002"][0]
        self.assertEqual(case["score"], 12.5)
        self.assertEqual(len(case["prior_failure_receipt_sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
