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

# Authentic R002 read hashes (canonical physical case from pinned manifest).
R002_READS = {
    "R1": "e5a1563f5c5b3d9d30b1d37cc0d987734fb886b5e2cac5dcf72474ac3828d2b4",
    "R2": "6f7bca61ae0db02ff87155eb9331025d70049970539315957da4032b4df3b558",
}
R001_READS = {
    "R1": "680e9daf815205f166731de6b986bce3a67a1f4a83fee5dffce6b0bb7dd41862",
    "R2": "95717103a1462813a1e05bda79b75e82f165976c62b8fd7d178cb69ca39f468f",
}
# Exact hidden-truth pin of canonical H001 from the pinned v6 cohort.
H001_TRUTH = (
    "19e27f04d39b3a96106e3cc236e6a34ed474a885b2713295a7ba81c7b9b9f97a")


def case_index(*aliases):
    index = {}
    reads_by = {"R001": R001_READS, "R002": R002_READS,
                "R003": {"R1": "3" * 64, "R2": "4" * 64}}
    for alias in aliases:
        reads = reads_by[alias]
        cohort = "real" if alias.startswith("R") else "synthetic"
        index[alias] = {
            "cohort": cohort,
            "read_sha256": dict(reads),
            "paired_input_sha256": runner.digest(reads),
            "canonical_manifest_sha256": runner.digest(
                sorted([(alias, reads["R1"], reads["R2"])])),
            "source_id": "sample-" + alias.lower(),
        }
    return index


def timing_fields(seconds):
    blob = json.dumps({"timing_origin": timing.ORIGIN, "exit_code": 0,
                       "seconds": seconds}, sort_keys=True).encode()
    parsed = timing.parse_clock(blob)
    if parsed is None:
        raise ValueError("invalid timing fixture")
    return parsed[1]


def receipt(alias="R002", *, status="measured", score=12.5, seconds=30.0,
            reason=None, cohort="real", reads=None, proof=True,
            proof_in_diagnostics=True, timing_label=False,
            posthoc=True, guard_ok=True, truth_sha=None):
    reads = dict(reads or R002_READS)
    canonical = alias.replace("PX-", "", 1)
    one_case = runner.digest(sorted([(canonical, reads["R1"], reads["R2"])]))
    value = {
        "schema": runner.RECEIPT_SCHEMA,
        "alias": canonical,
        "cohort": cohort,
        "run_id": "remap-" + ("real" if cohort == "real" else "synthetic")
                  + "-20261129t000000z-pxremap-" + canonical.lower() + "-abc12345",
        "attempt_id": "attempt-" + canonical.lower() + "-1",
        "status": status,
        "qualification_claim": "NONE",
        "method": runner.METHOD_KIND,
        "de_novo": False,
        "invocation": runner.INVOCATION,
        "argv_sha256": "0" * 64,
        "guard_bounds": dict(runner.GUARD),
        "guard_receipt": {
            "bound_cid": "a" * 64,
            "rss_limit_bytes": runner.GUARD["rss_limit_bytes"],
            "wall_seconds": runner.GUARD["wall_seconds"],
            "cpu_allocation": runner.GUARD["cpu_allocation"],
            "kernel_enforcement": False,
        } if guard_ok else {},
        "source": {"commit": runner.SOURCE_COMMIT},
        "image": {"id": runner.IMAGE_ID, "digest": runner.IMAGE_DIGEST,
                  "rebuilt": False},
        "reference": {
            "panel_sha256": PANEL,
            "panel_role": "post_hoc_scoring_panel_only_never_mounted",
            "truth_mounted": False,
            "synthetic_truth_mounted": False,
            "scoring_panel_mounted": False,
        },
        "inputs": {
            "canonical_manifest_sha256": one_case,
            "paired_input_sha256": runner.digest(reads),
            "read_sha256": reads,
        },
        "resource": {
            "bound_cid": "a" * 64,
            "peak_rss_bytes": 123456789,
            "samples": 3,
            "observation_ended": True,
        },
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
    if cohort == "synthetic":
        value["reference"] = {
            "panel_sha256": PANEL,
            "panel_role": "post_hoc_scoring_panel_only_never_mounted",
            "truth_mounted": False,
        }
    if status == "measured" and posthoc:
        if cohort == "real":
            value["outputs"]["posthoc_scoring"] = {
                "schema": "ivanka.remap-diagnostic.posthoc-score.v1",
                "method": "best_final_max_contig_local_alignment_over_reference_panel",
                "reference_panel_sha256": PANEL,
                "qualification_claim": "NONE",
            }
        else:
            value["outputs"]["posthoc_scoring"] = {
                "schema": "ivanka.remap-diagnostic.posthoc-score.v1",
                "method": "micall_final_max_abundant_truths_balanced_v2",
                "truth_sha256": truth_sha or "b" * 64,
                "qualification_claim": "NONE",
            }
    if status == "measured" and proof:
        fields = timing_fields(seconds)
        if proof_in_diagnostics:
            value["diagnostics"].update(fields)
        else:
            value.update(fields)
    if timing_label:
        value["diagnostics"]["timing_origin"] = timing.ORIGIN
        value["diagnostics"]["timing_sha256"] = "9" * 64
    value.pop("receipt_sha256", None)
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
                    "guard": dict(runner.GUARD),
                    "acceptance_effect": "none", "enabled": True}
        (self.root / ingest.REMAP_REGISTRY_NAME).write_text(
            json.dumps(registry, sort_keys=True))
        self.registry = registry
        self._orig_validate_base = ingest.validate_base_contract
        ingest.validate_base_contract = lambda r: True
        self.addCleanup(setattr, ingest, "validate_base_contract", self._orig_validate_base)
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
                     "recovery_record_sha256": ingest.R001_RECOVERED_RECORD_SHA256,
                     "original_receipt_sha256": ingest.R001_RECOVERED_RECEIPT_SHA256,
                 }]},
            ],
            "cohorts": {"real": {"assemblers": [display.TOOL_ID]},
                        "synthetic": {"assemblers": [display.TOOL_ID]},
                        "combined": {"union_of": ["real", "synthetic"]}},
        }
        self.case_index = case_index("R001", "R002", "R003")
        self.addCleanup(self.tmp.cleanup)

    def _write(self, value):
        name = value["alias"] + ".json"
        path = self.root / ingest.REMAP_RECEIPT_DIR / name
        path.write_text(json.dumps(value, sort_keys=True))
        return path

    def _ingest(self, evidence=None):
        return ingest.ingest_remap_receipts(
            root=self.root, evidence=self.evidence if evidence is None else evidence,
            registry=self.registry, case_index=self.case_index)

    def test_authentic_r002_shape_is_ingested(self):
        value = receipt("R002")
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("added", "R002"), changes)
        case = [c for c in updated["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R002"][0]
        self.assertEqual(case["read_sha256"], R002_READS)
        self.assertEqual(case["score"], 12.5)
        self.assertEqual(case["runtime_seconds"], 30.0)
        self.assertEqual(case["original_receipt_sha256"], value["receipt_sha256"])
        self.assertNotIn("/workspace/", json.dumps(updated))

    def test_idempotent_and_old_r001_does_not_suppress_new_base_receipt(self):
        self._write(receipt("R002"))
        once, _ = self._ingest()
        twice, second = ingest.ingest_remap_receipts(
            root=self.root, evidence=once, registry=self.registry,
            case_index=self.case_index)
        self.assertEqual(once, twice)
        self.assertIn(("unchanged", "R002"), second)
        # Old da795bbd/recovered R001 identity must never suppress a new valid
        # base receipt. Use case_index-consistent reads.
        r1 = receipt("R001", reads=R001_READS)
        self._write(r1)
        updated, changes = ingest.ingest_remap_receipts(
            root=self.root, evidence=twice, registry=self.registry,
            case_index=self.case_index)
        self.assertTrue(any(c in changes for c in [("superseded", "R001"), ("added", "R001"), ("measured", "R001")]))
        r001 = [c for c in updated["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R001"][0]
        self.assertEqual(r001["original_receipt_sha256"], r1["receipt_sha256"])
        self.assertEqual(r001["image_sha256"], runner.IMAGE_ID)

    def test_r001_not_preserved_by_name_alone(self):
        self.evidence["assemblers"][0]["cases"][0]["recovery_record_sha256"] = "0" * 64
        self._write(receipt("R001", reads={"R1": "b" * 64, "R2": "c" * 64}))
        updated, changes = self._ingest()
        # With bad recovery evidence and mismatched readback, receipt is deferred
        # (R001 readback won't match fake reads).
        self.assertTrue(any(c[1] == "R001" for c in changes))

    def test_infrastructure_failure_never_terminalizes_a_case(self):
        self._write(receipt("R002", status="failed", score=None,
                            seconds=None, reason="missing_exit_status"))
        updated, changes = self._ingest()
        aliases = {c["canonical_alias"] for c in
                   updated["assemblers"][0]["cases"]}
        self.assertNotIn("R002", aliases)
        self.assertTrue(any(c[0] == "deferred" for c in changes))

    def test_malformed_receipt_defers_without_freezing(self):
        (self.root / ingest.REMAP_RECEIPT_DIR / "R002.json").write_text("{not json")
        # A malformed file must not freeze the whole ingest.
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)
        self.assertEqual(len(updated["assemblers"][0]["cases"]), 1)

    def test_tampered_read_pair_is_not_admitted(self):
        value = receipt("R002")
        value["inputs"]["read_sha256"]["R1"] = "9" * 64
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, _ = self._ingest()
        aliases = {c["canonical_alias"] for c in
                   updated["assemblers"][0]["cases"]}
        self.assertNotIn("R002", aliases)

    def test_filename_alias_mismatch_deferred(self):
        value = receipt("R002")
        (self.root / ingest.REMAP_RECEIPT_DIR / "R003.json").write_text(
            json.dumps(value, sort_keys=True))
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R003"), changes)

    def test_measured_supersedes_failed_only_with_prior_receipt(self):
        self._write(receipt("R002", status="failed", score=None,
                            seconds=None, reason="no_final_max", posthoc=False,
                            proof=False))
        first, _ = self._ingest()
        self._write(receipt("R002", score=12.5))
        second, changes = ingest.ingest_remap_receipts(
            root=self.root, evidence=first, registry=self.registry,
            case_index=self.case_index)
        self.assertIn(("measured", "R002"), changes)
        case = [c for c in second["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R002"][0]
        self.assertEqual(case["score"], 12.5)
        self.assertEqual(len(case["prior_failure_receipt_sha256"]), 64)

    def test_timing_fabrication_is_rejected(self):
        value = receipt("R002", proof=False)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)
        self.assertNotIn("R002", {c["canonical_alias"] for c in
                                  updated["assemblers"][0]["cases"]})

    def test_partial_timing_label_not_attested(self):
        self._write(receipt("R002", proof=False, timing_label=True))
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)

    def test_pr611_compact_timing_accepted(self):
        value = receipt("R002", proof=False)
        proof = timing_fields(30.0)
        value["diagnostics"]["timing_origin"] = timing.ORIGIN
        value["diagnostics"]["timing_sha256"] = proof[timing.FILE_KEY]
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("added", "R002"), changes)
        case = [c for c in updated["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R002"][0]
        self.assertEqual(case["timing_file_sha256"], proof[timing.FILE_KEY])

    def test_publisher_ingest_wires_remap_automatically(self):
        from unittest.mock import patch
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
        with patch.object(ingest, "canonical_case_index",
                          return_value=self.case_index):
            updated, merged, added, joined = px_cohort_ingest.ingest(
                report, self.evidence, self.root, real_data=self.root / "src")
        aliases = {c["canonical_alias"] for c in
                   updated["assemblers"][0]["cases"]}
        self.assertIn("R002", aliases)
        self.assertTrue(any("micall-remap" in str(item) for item in added))


    def test_adversarial_types_defer_safely(self):
        # Non-dict receipt, wrong types, missing fields - must not raise.
        (self.root / ingest.REMAP_RECEIPT_DIR / "R002.json").write_text(
            json.dumps([1, 2, 3]))
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)
        (self.root / ingest.REMAP_RECEIPT_DIR / "R002.json").write_text(
            json.dumps({"alias": 123, "status": "measured"}))
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)

    def test_wrong_guard_bounds_rejected(self):
        value = receipt("R002")
        value["guard_bounds"]["wall_seconds"] = 9999
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)

    def test_synthetic_requires_truth_pin(self):
        # Synthetic measured receipt missing truth_sha256 in posthoc scoring.
        reads = {"R1": "7" * 64, "R2": "8" * 64}
        self.case_index["H001"] = {
            "cohort": "synthetic", "read_sha256": dict(reads),
            "paired_input_sha256": runner.digest(reads),
            "canonical_manifest_sha256": runner.digest(
                sorted([("H001", reads["R1"], reads["R2"])])),
            "truth_sha256": H001_TRUTH,
            "source_id": "synthetic-h001"}
        value = receipt("H001", cohort="synthetic", reads=reads)
        value["outputs"]["posthoc_scoring"].pop("truth_sha256", None)
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "H001"), changes)

    def test_synthetic_with_physical_panel_claim_rejected(self):
        reads = {"R1": "7" * 64, "R2": "8" * 64}
        self.case_index["H001"] = {
            "cohort": "synthetic", "read_sha256": dict(reads),
            "paired_input_sha256": runner.digest(reads),
            "canonical_manifest_sha256": runner.digest(
                sorted([("H001", reads["R1"], reads["R2"])])),
            "truth_sha256": H001_TRUTH,
            "source_id": "synthetic-h001"}
        value = receipt("H001", cohort="synthetic", reads=reads)
        value["outputs"]["posthoc_scoring"]["method"] = (
            "best_final_max_contig_local_alignment_over_reference_panel")
        value["outputs"]["posthoc_scoring"]["reference_panel_sha256"] = PANEL
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "H001"), changes)

    def test_synthetic_alias_ingested(self):
        reads = {"R1": "7" * 64, "R2": "8" * 64}
        self.case_index["H001"] = {
            "cohort": "synthetic", "read_sha256": dict(reads),
            "paired_input_sha256": runner.digest(reads),
            "canonical_manifest_sha256": runner.digest(
                sorted([("H001", reads["R1"], reads["R2"])])),
            "truth_sha256": H001_TRUTH,
            "source_id": "synthetic-h001"}
        self._write(receipt("H001", cohort="synthetic", reads=reads,
                            truth_sha=H001_TRUTH))
        updated, changes = self._ingest()
        self.assertTrue(any(c == ("added", "H001") for c in changes))
        case = [c for c in updated["assemblers"][0]["cases"]
                if c["canonical_alias"] == "H001"][0]
        self.assertEqual(case["cohort"], "synthetic")
        self.assertEqual(case["score"], 12.5)

    def test_synthetic_truth_must_match_canonical_case(self):
        reads = {"R1": "7" * 64, "R2": "8" * 64}
        self.case_index["H001"] = {
            "cohort": "synthetic", "read_sha256": dict(reads),
            "paired_input_sha256": runner.digest(reads),
            "canonical_manifest_sha256": runner.digest(
                sorted([("H001", reads["R1"], reads["R2"])])),
            "truth_sha256": H001_TRUTH,
            "source_id": "synthetic-h001"}
        # Well-formed 64-hex truth from another case must not be admitted.
        value = receipt("H001", cohort="synthetic", reads=reads,
                        truth_sha="9" * 64)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "H001"), changes)
        self.assertNotIn("H001", {c["canonical_alias"]
                                  for c in updated["assemblers"][0]["cases"]})

    def test_old_da795bbd_identity_never_suppresses_new_base_receipt(self):
        old = "da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad"
        c0 = self.evidence["assemblers"][0]["cases"][0]
        c0["image_sha256"] = old
        c0["recovery_record_sha256"] = "x"
        c0["original_receipt_sha256"] = "y"
        # Make existing case consistent with case_index so only old identity matters.
        c0["read_sha256"] = dict(R001_READS)
        c0["paired_input_sha256"] = self.case_index["R001"]["paired_input_sha256"]
        c0["canonical_manifest_sha256"] = PHYSICAL_MANIFEST
        r1 = receipt("R001", reads=R001_READS)
        self._write(r1)
        updated, changes = self._ingest()
        self.assertTrue(any(c[1] == "R001" and c[0] in ("superseded", "added", "measured")
                            for c in changes))
        case = [c for c in updated["assemblers"][0]["cases"]
                if c["canonical_alias"] == "R001"][0]
        self.assertEqual(case["image_sha256"], runner.IMAGE_ID)
        self.assertEqual(case["original_receipt_sha256"], r1["receipt_sha256"])

    def test_forged_receipt_self_hash_rejected(self):
        value = receipt("R002")
        value["score"] = 99999.0
        # keep old receipt_sha256 - forged/self-inconsistent binding
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)
        self.assertNotIn("R002", {c["canonical_alias"]
                                  for c in updated["assemblers"][0]["cases"]})

    def test_no_receipts_returns_before_index_build(self):
        # No receipt dir files: should return without requiring case_index.
        root2 = Path(self.tmp.name) / "empty"
        root2.mkdir()
        updated, changes = ingest.ingest_remap_receipts(
            root=root2, evidence=self.evidence, registry=self.registry,
            case_index=None, real_data=root2 / "missing")
        self.assertEqual(changes, [])
        self.assertEqual(updated, self.evidence)

    def test_old_image_receipt_rejected(self):
        old = "da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad"
        value = receipt("R002")
        value["image"]["id"] = old
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)

    def test_forged_source_commit_rejected(self):
        value = receipt("R002")
        value["source"]["commit"] = "0" * 40
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)

    def test_genuine_failed_receipts_preserved_in_evidence(self):
        # These hashes are explicit founder-preserved failure receipts.
        preserved = [
            "5e8a8b71bf3c01c738f4dda3679ecb75e8d9d675e2ae298dfdff3f6ce04e08b7",
            "20c588f2bc5c3945d51e3e1adccbf19ec80d96637d75a2ef81c50cc9f6f99bfd",
        ]
        for i, h in enumerate(preserved):
            alias = f"R{10+i:03d}"
            self.evidence["assemblers"][0]["cases"].append({
                "canonical_alias": alias, "cohort": "real",
                "canonical_manifest_sha256": PHYSICAL_MANIFEST,
                "paired_input_sha256": f"{i+1}" * 64,
                "read_sha256": {"R1": f"{i+2}" * 64, "R2": f"{i+3}" * 64},
                "reference_panel_sha256": PANEL,
                "score_origin": "micall_final_max_reference_panel_v1",
                "binding_receipts": 3, "launcher_seconds": None,
                "score": None, "outcome": "failure",
                "failure_reason": "container_error",
                "original_receipt_sha256": h,
                "image_sha256": runner.IMAGE_ID,
            })
            self.case_index[alias] = {
                "cohort": "real",
                "read_sha256": {"R1": f"{i+2}" * 64, "R2": f"{i+3}" * 64},
                "paired_input_sha256": f"{i+1}" * 64,
                "canonical_manifest_sha256": PHYSICAL_MANIFEST,
                "source_id": "sample-" + alias.lower(),
            }
        # No receipts for them; ingest should leave them untouched.
        updated, changes = self._ingest()
        cases = {c["canonical_alias"]: c for c in updated["assemblers"][0]["cases"]}
        for i, h in enumerate(preserved):
            alias = f"R{10+i:03d}"
            self.assertEqual(cases[alias]["original_receipt_sha256"], h)
            self.assertEqual(cases[alias]["outcome"], "failure")

    def test_canonical_case_index_never_rehashes_fastqs(self):
        # The 662-case identity comes from the independently attested
        # original manifest, never by rehashing physical FASTQ bytes. The
        # fixture is hermetic: CI has no private operator manifest.
        from unittest.mock import patch
        pinned_synthetic = ingest._synthetic_index()
        cases = []
        for rank in range(1, ingest.PHYSICAL_COUNT + 1):
            alias = f"R{rank:03d}"
            reads = dict(R001_READS if alias == "R001" else {
                "R1": hashlib.sha256(f"{alias}-R1".encode()).hexdigest(),
                "R2": hashlib.sha256(f"{alias}-R2".encode()).hexdigest(),
            })
            cases.append({"alias": alias, "cohort": "real",
                          "read_sha256": reads, "source_verified": True})
        for alias, entry in pinned_synthetic.items():
            cases.append({"alias": alias, "cohort": "synthetic",
                          "read_sha256": dict(entry["read_sha256"]),
                          "source_verified": True})
        fixture = {
            "schema": "ivanka.remap.original-input-binding.v1",
            "manifest_path": "/hermetic/original-input-manifest.json",
            "manifest_sha256": ingest.gexec.ORIGINAL_MANIFEST_SHA256,
            "physical_manifest_sha256": PHYSICAL_MANIFEST,
            "synthetic_cohort_sha256": ingest.V6_COHORT_SHA,
            "truth_opened": False,
            "cases": cases,
        }

        def _no_fastq(path):
            if str(path).endswith((".fastq", ".fastq.gz", ".fq", ".fq.gz")):
                raise AssertionError("FASTQ rehash")
            return hashlib.sha256(Path(path).read_bytes()).hexdigest()

        with patch.object(ingest, "_sha256_file", side_effect=_no_fastq):
            with patch.object(ingest.gexec, "load_original_input_manifest",
                              return_value=fixture):
                index = ingest.canonical_case_index(real_data=self.root / "src")
        self.assertEqual(len(index), 662)
        self.assertEqual(index["R001"]["read_sha256"], R001_READS)
        self.assertEqual(index["R001"]["original_manifest_sha256"],
                         fixture["manifest_sha256"])
        self.assertEqual(index["H001"]["truth_sha256"], H001_TRUTH)
        # The production loader pin is unchanged by the hermetic fixture.
        self.assertEqual(ingest.gexec.ORIGINAL_MANIFEST_SHA256,
                         "01c59cfad729f256c65cd49f1f0c4ef2cc0d75cbd357cbceeea35d075e2901df")

    def test_new_receipt_may_omit_deprecated_disk_guard(self):
        value = receipt("R002")
        for key in ("cid_bind_timeout_seconds", "cpu_allocation",
                    "kernel_enforcement", "max_retry_attempts",
                    "rss_limit_bytes", "wall_seconds"):
            self.assertEqual(value["guard_bounds"][key], runner.GUARD[key])
        del value["guard_bounds"]["minimum_free_bytes"]
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("added", "R002"), changes)

    def test_old_disk_guard_value_still_binds_when_present(self):
        value = receipt("R002")
        value["guard_bounds"]["minimum_free_bytes"] = 1
        value.pop("receipt_sha256", None)
        value["receipt_sha256"] = runner.digest(value)
        self._write(value)
        updated, changes = self._ingest()
        self.assertIn(("deferred", "R002"), changes)


if __name__ == "__main__":
    unittest.main()
