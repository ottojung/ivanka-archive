"""Default remap roster visibility: pending/null, no fake scores, publisher-safe."""
import json
import unittest

from assembler_bench import current_publish
from assembler_bench import public_view
from assembler_bench import remap_diagnostic as remap
from test_remap_diagnostic import (make_attested_inputs, make_case,
                                   make_public_report as make_diag_public_report,
                                   make_registry, make_rows)
from assembler_bench.current_inputs import PANEL, PHYSICAL_MANIFEST
from assembler_bench.current_validation_v2 import V6_COHORT_SHA
from assembler_bench.remap_runner import (IMAGE_ID, INVOCATION_SHA256,
                                          METHOD_KIND, SOURCE_COMMIT)
from assembler_bench.px_timing_semantics import METHOD_VERSION


def make_public_report():
    sample = {
        "alias": "R001",
        "score": {"iva": 91.0, "ivanka": 90.0},
        "seconds": {"iva": 12.0, "ivanka": 11.0},
        "diagnostics": {"iva": {}, "ivanka": {}},
        "measurement_evidence": {"iva": {}, "ivanka": {}},
        "failures": [],
        "outcome": "success",
    }
    run = {
        "id": "synthetic-current",
        "cohort": "synthetic",
        "tools": ["ivanka", "iva"],
        "roster": [
            {"id": "ivanka", "name": "Ivanka", "status": "measured",
             "provenance": {}, "cases": []},
            {"id": "iva", "name": "IVA", "status": "measured",
             "provenance": {}, "cases": []},
        ],
        "samples": [sample],
        "expected_sample_count": 1,
        "sample_count": 1,
        "tool_progress": {
            "ivanka": {"expected": 1, "finished": 1, "failed": 0},
            "iva": {"expected": 1, "finished": 1, "failed": 0},
        },
        "images": {"ivanka": "sha", "iva": "sha"},
        "dominance_matrix": {"schema": "ivanka.assembler-bench.dominance.v1",
                             "tools": ["ivanka", "iva"], "cells": []},
    }
    return {"schema": "ivanka.assembler-bench.public.v1", "runs": [run]}


def make_evidence():
    return {
        "schema": public_view.EVIDENCE_SCHEMA,
        "title": "t",
        "assemblers": [
            {"id": "ivanka", "name": "Ivanka", "status": "measured",
             "provenance": {}, "cases": []},
            {"id": "iva", "name": "IVA", "status": "measured",
             "provenance": {}, "cases": []},
        ],
        "cohorts": {
            "real": {"assemblers": ["ivanka", "iva"]},
            "synthetic": {"assemblers": ["ivanka", "iva"]},
            "combined": {"union_of": ["real", "synthetic"]},
        },
    }


class DefaultRemapRosterTests(unittest.TestCase):
    def test_ensure_default_roster_adds_pending_visible_tool(self):
        report = make_public_report()
        remap.ensure_default_roster(report)
        run = report["runs"][0]
        self.assertIn(remap.TOOL_ID, run["tools"])
        self.assertEqual(run["tool_labels"][remap.TOOL_ID], remap.LABEL)
        self.assertEqual(run["tool_modes"][remap.TOOL_ID]["kind"], "reference-based")
        self.assertFalse(run["tool_modes"][remap.TOOL_ID]["de_novo"])
        entry = [r for r in run["roster"] if r["id"] == remap.TOOL_ID][0]
        self.assertEqual(entry["status"], "pending")
        self.assertEqual(entry["cases"], [])
        self.assertEqual(run["tool_progress"][remap.TOOL_ID],
                         {"expected": 1, "finished": 0, "failed": 0})
        sample = run["samples"][0]
        self.assertIsNone(sample["score"][remap.TOOL_ID])
        self.assertIsNone(sample["seconds"][remap.TOOL_ID])
        self.assertEqual(sample["diagnostics"][remap.TOOL_ID], {})
        self.assertEqual(sample["measurement_evidence"][remap.TOOL_ID], {})
        self.assertNotIn(remap.TOOL_ID, sample.get("failures", []))

    def test_ensure_default_roster_idempotent_no_fake_scores(self):
        report = make_public_report()
        remap.ensure_default_roster(report)
        once = json.dumps(report, sort_keys=True)
        remap.ensure_default_roster(report)
        twice = json.dumps(report, sort_keys=True)
        self.assertEqual(once, twice)
        self.assertIsNone(report["runs"][0]["samples"][0]["score"][remap.TOOL_ID])

    def test_qualification_view_still_strips_default_roster(self):
        report = make_public_report()
        remap.ensure_default_roster(report)
        view = remap.qualification_view(report)
        self.assertNotIn(remap.TOOL_ID, view["runs"][0]["tools"])
        self.assertNotIn(remap.TOOL_ID, json.dumps(view))

    def test_publisher_merge_cannot_erase_remap_roster(self):
        report = make_public_report()
        evidence = make_evidence()
        merged, _ = public_view.merge_evidence(report, evidence)
        run = merged["runs"][0]
        self.assertIn(remap.TOOL_ID, run["tools"])
        self.assertEqual(run["tool_labels"][remap.TOOL_ID], remap.LABEL)
        self.assertEqual(run["tool_modes"][remap.TOOL_ID]["kind"], "reference-based")
        entry = [r for r in run["roster"] if r["id"] == remap.TOOL_ID][0]
        self.assertEqual(entry["name"], remap.LABEL)
        self.assertEqual(entry["status"], "pending")
        self.assertIsNone(run["samples"][0]["score"][remap.TOOL_ID])
        # A second merge (publisher re-run) must keep it.
        merged2, _ = public_view.merge_evidence(merged, evidence)
        self.assertIn(remap.TOOL_ID, merged2["runs"][0]["tools"])

    def test_no_fake_scores_or_failures_added(self):
        report = make_public_report()
        remap.ensure_default_roster(report)
        sample = report["runs"][0]["samples"][0]
        self.assertNotIn(remap.TOOL_ID, sample.get("failures", []))
        self.assertEqual(sample["outcome"], "success")
        self.assertIsNone(sample["score"][remap.TOOL_ID])
        self.assertIsNone(sample["seconds"][remap.TOOL_ID])

    def test_publisher_cannot_erase_measured_rows(self):
        report = make_public_report()
        evidence = make_evidence()
        merged, _ = public_view.merge_evidence(report, evidence)
        sample = merged["runs"][0]["samples"][0]
        self.assertEqual(sample["score"]["iva"], 91.0)
        self.assertEqual(sample["seconds"]["ivanka"], 11.0)
        # A regenerated roster that omits a measured arm must fail closed.
        bad = make_evidence()
        bad["cohorts"]["synthetic"]["assemblers"] = ["iva"]
        bad["cohorts"]["real"]["assemblers"] = ["iva"]
        with self.assertRaises(ValueError):
            public_view.merge_evidence(merged, bad)


def _monotone_run(remap_status, score=None, receipt=True):
    score_row = {"iva": 91.0, remap.TOOL_ID: score}
    seconds_row = {"iva": 12.0, remap.TOOL_ID: score}
    sample = {
        "alias": "R001",
        "score": score_row,
        "seconds": seconds_row,
        "diagnostics": {"iva": {}, remap.TOOL_ID: {}},
        "failures": [] if remap_status == "measured" else [remap.TOOL_ID],
        "outcome": "success" if remap_status == "measured" else "failure",
    }
    if remap_status == "failed":
        # The genuine failed receipt must remain in history.
        sample["measurement_evidence"] = {
            remap.TOOL_ID: {"receipt_sha256": "b" * 64}}
    if remap_status == "measured":
        sample["measurement_evidence"] = {
            remap.TOOL_ID: {
                "receipt_sha256": "a" * 64,
                "prior_failure_receipt_sha256": "b" * 64,
                "canonical_manifest_sha256": PHYSICAL_MANIFEST,
                "reference_panel_sha256": PANEL,
                "image_sha256": IMAGE_ID,
                "frozen_master_commit": SOURCE_COMMIT,
                "invocation_sha256": INVOCATION_SHA256,
                "method": METHOD_KIND,
                "denovo": False,
                "canonical_alias": "R001",
                "paired_input_sha256": "c" * 64,
                "read_sha256": {"R1": "d" * 64, "R2": "e" * 64},
            }
        } if receipt else {}
    return {
        "id": "current-real", "cohort": "real", "images": {},
        "expected_sample_count": 1, "tools": ["iva", "ivanka", remap.TOOL_ID],
        "tool_progress": {
            "iva": {"finished": 1, "failed": 0},
            "ivanka": {"finished": 1, "failed": 0},
            remap.TOOL_ID: {"finished": 1, "failed":
                            0 if remap_status == "measured" else 1},
        },
        "roster": [
            {"id": "iva", "name": "IVA", "status": "measured",
             "provenance": {}, "cases": []},
            {"id": "ivanka", "name": "Ivanka", "status": "measured",
             "provenance": {}, "cases": []},
            {"id": remap.TOOL_ID, "name": remap.LABEL,
             "status": remap_status, "provenance": {}, "cases": []},
        ],
        "samples": [sample],
    }


class RecoveryEvidenceTests(unittest.TestCase):
    def test_regeneration_preserves_recovered_case_evidence(self):
        """Operator's R001 recovery case must survive a publisher re-run."""
        report = make_public_report()
        report["runs"][0]["cohort"] = "real"
        evidence = make_evidence()
        case = {
            "canonical_alias": "R001", "cohort": "real",
            "canonical_manifest_sha256": PHYSICAL_MANIFEST,
            "paired_input_sha256": "1" * 64,
            "input_sha256": {"R1": "2" * 64, "R2": "3" * 64},
            "reference_panel_sha256": PANEL,
            "binding_receipts": 3, "launcher_seconds": None,
            "score": 1005.0, "score_origin": "micall_final_max_reference_panel_v1",
            "outcome": "success",
            "runtime_seconds": 599.944011035,
            "timing_origin": "micall_in_container_monotonic_v1",
            "timing_method_version": METHOD_VERSION,
            "timer_source_sha256": "c5baab15b8c54f27b5cfbaf459f8647707e1e9618577b803ee3440e3e661eb4e",
            "timing_file_sha256": "4" * 64,
            "recovery_record_sha256": "5" * 64,
            "original_receipt_sha256": "6" * 64,
            "timing_json_sha256": "7" * 64,
            "execution_json_sha256": "8" * 64,
        }
        evidence["assemblers"].append({
            "id": remap.TOOL_ID, "name": remap.LABEL, "status": "measured",
            "provenance": {}, "cases": [case]})
        evidence["cohorts"]["real"]["assemblers"].append(remap.TOOL_ID)
        merged, joined = public_view.merge_evidence(report, evidence)
        sample = merged["runs"][0]["samples"][0]
        self.assertEqual(sample["score"][remap.TOOL_ID], 1005.0)
        self.assertEqual(sample["seconds"][remap.TOOL_ID], 599.944011035)
        kept = sample["measurement_evidence"][remap.TOOL_ID]
        for key in ("recovery_record_sha256", "original_receipt_sha256",
                    "timing_json_sha256", "execution_json_sha256",
                    "runtime_seconds", "timing_file_sha256"):
            self.assertEqual(kept[key], case[key], key)
        # A second regeneration must be idempotent and keep the same proof.
        again, joined2 = public_view.merge_evidence(merged, evidence)
        self.assertEqual(again, merged)
        self.assertEqual(joined2, [])


class GenerationProofTests(unittest.TestCase):
    def test_merge_emits_canonical_pins_and_retains_failed_receipt(self):
        report = make_diag_public_report()
        registry = make_registry(
            reference_panel_sha256=PANEL,
            inputs={"real": PHYSICAL_MANIFEST, "synthetic": V6_COHORT_SHA})
        failed = make_case(status="failed", receipt_sha256="b" * 64,
                           canonical_manifest_sha256=PHYSICAL_MANIFEST,
                           reference_panel_sha256=PANEL)
        rows = make_rows([failed])
        rows["invocation_sha256"] = INVOCATION_SHA256
        att = make_attested_inputs([failed])
        att["R001"]["canonical_manifest_sha256"] = PHYSICAL_MANIFEST
        merged, joined = remap.merge_diagnostic_report(
            report, registry, rows, attested_inputs=att)
        self.assertEqual(joined, 1)
        sample = merged["runs"][0]["samples"][0]
        evidence = sample["measurement_evidence"][remap.TOOL_ID]
        self.assertEqual(evidence["canonical_manifest_sha256"], PHYSICAL_MANIFEST)
        self.assertEqual(evidence["canonical_alias"], "R001")
        self.assertEqual(evidence["reference_panel_sha256"], PANEL)
        self.assertEqual(evidence["invocation_sha256"], INVOCATION_SHA256)
        # The failed receipt is retained for the next attempt; a retry that
        # omits it cannot satisfy monotone's canonical proof.
        self.assertEqual(evidence["receipt_sha256"], "b" * 64)


class MonotoneRetryTests(unittest.TestCase):
    def test_genuine_failed_remap_can_become_authentic_retry_success(self):
        prior = {"runs": [_monotone_run("failed")]}
        current = {"runs": [_monotone_run("measured", score=88.5, receipt=True)]}
        current_publish.monotone(prior, current)  # must not raise

    def test_unverified_remap_failure_removal_still_fails_closed(self):
        prior = {"runs": [_monotone_run("failed")]}
        current = {"runs": [_monotone_run("measured", score=88.5, receipt=False)]}
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, current)
        # No score at all is also not a verified success.
        current = {"runs": [_monotone_run("measured", score=None, receipt=True)]}
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, current)

    def test_other_comparators_still_require_recovery_proof(self):
        prior_run = _monotone_run("failed")
        prior_run["samples"][0]["failures"].append("ivanka")
        current_run = _monotone_run("failed")  # ivanka failure removed
        with self.assertRaises(ValueError):
            current_publish.monotone({"runs": [prior_run]},
                                     {"runs": [current_run]})

    def test_non_hex_receipt_infinite_score_and_missing_seconds_rejected(self):
        prior = {"runs": [_monotone_run("failed")]}
        current = _monotone_run("measured", score=88.5, receipt=True)
        ev = current["samples"][0]["measurement_evidence"][remap.TOOL_ID]
        ev["receipt_sha256"] = "A" * 64  # not lowercase hex
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, {"runs": [current]})
        ev["receipt_sha256"] = "a" * 64
        ev["prior_failure_receipt_sha256"] = "b" * 63  # history drift
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, {"runs": [current]})
        ev["prior_failure_receipt_sha256"] = "b" * 64
        ev["canonical_manifest_sha256"] = "0" * 64  # wrong cohort pin
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, {"runs": [current]})
        ev["canonical_manifest_sha256"] = PHYSICAL_MANIFEST
        current["samples"][0]["score"][remap.TOOL_ID] = float("inf")
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, {"runs": [current]})
        current["samples"][0]["score"][remap.TOOL_ID] = 88.5
        current["samples"][0]["seconds"][remap.TOOL_ID] = None
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, {"runs": [current]})

    def test_live_publish_cannot_erase_remap_roster(self):
        prior = {"runs": [_monotone_run("failed")]}
        current = _monotone_run("failed")
        current["tools"].remove(remap.TOOL_ID)
        current["roster"] = [x for x in current.get("roster", [])
                             if x.get("id") != remap.TOOL_ID]
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, {"runs": [current]})

    def test_live_publish_cannot_revert_measured_remap_to_pending(self):
        prior = {"runs": [_monotone_run("measured", score=88.5, receipt=True)]}
        current = _monotone_run("failed")
        with self.assertRaises(ValueError):
            current_publish.monotone(prior, {"runs": [current]})


if __name__ == "__main__":
    unittest.main()
