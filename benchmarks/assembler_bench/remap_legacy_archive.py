"""Scoped migration of the historical shared-image R001 remap observation.

The prior R001 row came from a guarded invocation using the Ivanka image
(da795bbd..., OCI labels assembler=ivanka, revision 8511b5da...), not the
verified upstream frozen MiCall BASE image. It is immutable evidence of that
historical invocation; it must not be counted under the base-image remap
roster. This module removes only that exact receipt-bound row from public
documents and records it in a private archive. No other case, tool or
provenance field is changed.
"""
import copy
import hashlib
import json

from .remap_diagnostic import TOOL_ID

LEGACY_RECEIPT_SHA256 = (
    "c9c68ba8ec9d924e6d59bfe9d7dfff999bc5c6211ff0ee2a8e5ecdcbe8e2a3f8")
LEGACY_RECOVERY_SHA256 = (
    "78ff052721499af9c1129d62e14b22d6bce000f8ac7353f4a5b5b33dff64e263")
LEGACY_FAILURE_RECEIPTS = frozenset((
    "5e8a8b71bf3c01c738f4dda3679ecb75e8d9d675e2ae298dfdff3f6ce04e08b7",
    "20c588f2bc5c3945d51e3e1adccbf19ec80d96637d75a2ef81c50cc9f6f99bfd",
))
LEGACY_SCORE = 1005.0
LEGACY_SECONDS = 599.944011035
LEGACY_IMAGE_ID = (
    "da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad")
LEGACY_SOURCE_COMMIT = "8458f9e5d34c39a6694b1fb6a40e055d7ce89553"
LEGACY_ALIASES = frozenset(("R001", "R-R001"))


def _digest(payload):
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def legacy_case(case):
    """True only for the exact historical Ivanka-image R001 remap case."""
    if not isinstance(case, dict) or case.get("canonical_alias") != "R001":
        return False
    return (case.get("original_receipt_sha256") == LEGACY_RECEIPT_SHA256
            and case.get("recovery_record_sha256") == LEGACY_RECOVERY_SHA256
            and case.get("image_sha256") == LEGACY_IMAGE_ID
            and case.get("source_commit") == LEGACY_SOURCE_COMMIT
            and case.get("score") == LEGACY_SCORE
            and case.get("runtime_seconds") == LEGACY_SECONDS
            and case.get("outcome") == "success")


def legacy_measurement(sample, cohort):
    """True only for the exact joined historical R001 remap sample row."""
    if not isinstance(sample, dict) or sample.get("alias") not in LEGACY_ALIASES:
        return False
    if sample.get("score", {}).get(TOOL_ID) != LEGACY_SCORE:
        return False
    if sample.get("seconds", {}).get(TOOL_ID) != LEGACY_SECONDS:
        return False
    proof = (sample.get("measurement_evidence") or {}).get(TOOL_ID)
    if not isinstance(proof, dict):
        return False
    if (proof.get("original_receipt_sha256") != LEGACY_RECEIPT_SHA256
            or proof.get("recovery_record_sha256") != LEGACY_RECOVERY_SHA256
            or proof.get("image_sha256") != LEGACY_IMAGE_ID
            or proof.get("source_commit") != LEGACY_SOURCE_COMMIT):
        return False
    # A combined run republishes the same physical case under an R- alias.
    if cohort == "combined" and sample["alias"] not in ("R-R001",):
        return False
    if cohort == "real" and sample["alias"] != "R001":
        return False
    return True


def archive_payload(evidence, report):
    """Private, explicit archive of the legacy observation (never published)."""
    archived = {"schema": "ivanka.remap-historical-archive.v1", "tool_id": TOOL_ID,
                "note": ("Historical Ivanka-image invocation; immutable receipt "
                         "preserved; NOT a verified upstream base-image remap "
                         "measurement and NOT counted under the current "
                         "base-image remap roster."),
                "alias": "R001", "cases": [], "samples": []}
    for item in evidence.get("assemblers", []):
        if item.get("id") != TOOL_ID:
            continue
        for case in item.get("cases", []):
            if legacy_case(case):
                archived["cases"].append(copy.deepcopy(case))
    for run in report.get("runs", []):
        for sample in run.get("samples", []):
            if legacy_measurement(sample, run.get("cohort")):
                archived["samples"].append({
                    "cohort": run["cohort"],
                    "alias": sample["alias"],
                    "score": copy.deepcopy(sample.get("score")),
                    "seconds": copy.deepcopy(sample.get("seconds")),
                    "diagnostics": copy.deepcopy(
                        (sample.get("diagnostics") or {}).get(TOOL_ID, {})),
                    "measurement_evidence": copy.deepcopy(
                        (sample.get("measurement_evidence") or {}).get(TOOL_ID, {})),
                })
    archived["failure_receipts"] = sorted(LEGACY_FAILURE_RECEIPTS)
    archived["receipt_sha256"] = LEGACY_RECEIPT_SHA256
    archived["recovery_record_sha256"] = LEGACY_RECOVERY_SHA256
    archived["digest"] = _digest(archived)
    return archived


def remove_legacy(evidence, report):
    """Return (evidence, report, archived) with only the legacy row removed."""
    result_evidence = copy.deepcopy(evidence)
    result_report = copy.deepcopy(report)
    archived = archive_payload(evidence, report)
    for item in result_evidence.get("assemblers", []):
        if item.get("id") != TOOL_ID:
            continue
        cases = item.get("cases", [])
        item["cases"] = [case for case in cases if not legacy_case(case)]
    for run in result_report.get("runs", []):
        for sample in run.get("samples", []):
            if not legacy_measurement(sample, run.get("cohort")):
                continue
            sample.setdefault("score", {})[TOOL_ID] = None
            sample.setdefault("seconds", {})[TOOL_ID] = None
            diagnostics = sample.setdefault("diagnostics", {})
            if isinstance(diagnostics, dict):
                diagnostics[TOOL_ID] = {}
            proof = sample.setdefault("measurement_evidence", {})
            if isinstance(proof, dict):
                proof[TOOL_ID] = {}
    return result_evidence, result_report, archived
