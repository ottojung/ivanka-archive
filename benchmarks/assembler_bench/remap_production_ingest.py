"""Automatic publication ingestion of scheduler-produced remap receipts.

``px_remap_dispatch`` writes one immutable, arm-bound receipt per diagnostic
case into ``<scheduler root>/remap/receipts/<alias>.json``. This module is the
publication-side boundary: it admits only receipts that pass the scheduler's
exact arm binding, preserves the already-published authentic R001 recovery,
and emits ordinary neutral case evidence for every new terminal arm. No live
runner is invoked, no private path is copied into public data, and no evidence
is invented from an infrastructure deferral.
"""
import copy
import hashlib
import json
import math
import re
from pathlib import Path

from . import px_timing_semantics as timing
from . import remap_diagnostic as display
from . import remap_runner as runner
from .current_inputs import PANEL, PHYSICAL_MANIFEST
from .current_validation_v2 import V6_COHORT_SHA

SHA64 = re.compile(r"^[0-9a-f]{64}\Z")
# The PR604 scheduler publishes receipts under canonical aliases (R###/H###),
# matching remap_runner.ALIAS and the guarded CLI. The legacy PX- prefix is
# still accepted for receipts produced by older fixtures, but the underlying
# canonical alias is always the public case identity.
ALIAS = re.compile(r"^(?:PX-)?([RH][0-9]{3})\Z")
# Mirrors the PR604 dispatch contract so this boundary works on current main
# and on the merged scheduler without depending on unpublished symbols.
REMAP_RECEIPT_DIR = "remap/receipts"
REMAP_REGISTRY_NAME = "remap-scheduling-registry.json"
REMAP_TOOL_ID = display.TOOL_ID
REMAP_TERMINAL_STATUSES = frozenset(("measured", "failed", "unavailable"))
REMAP_INFRA_FAILURE_REASONS = frozenset((
    "missing_exit_status", "watchdog_failed", "heartbeat_missing",
    "authorization_rejected", "exclusive_slot", "reserve",
    "startup_not_ready", "identity_lost"))
PRIVATE = re.compile(r"/workspace/|/home/|\.fastq", re.IGNORECASE)
# An authentic R001 recovery is already on the site with its immutable
# receipts; no scheduler receipt may silently replace that row.
PRESERVED_ALIASES = frozenset(("R001",))


def _digest(payload):
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _canonical_alias(alias):
    """Return the canonical case identity of a scheduler or legacy alias."""
    match = ALIAS.fullmatch(alias) if isinstance(alias, str) else None
    return match.group(1) if match else None


def _timing_proof(receipt):
    """Return a complete timing proof only when the receipt itself seals it.

    A bare ``seconds`` value, a differently named ``timing_sha256`` label and
    hardcoded method identities are not proof. The four pinned proof keys must
    come together from one receipt-owned source so comparability cannot be
    assembled from fragments.
    """
    for source in (receipt, receipt.get("diagnostics")):
        proof = timing.timing_fields(source)
        if proof:
            return proof
    return None


def _verify_receipt(receipt, registry):
    """Independently bind a complete receipt to the exact scheduler arm."""
    if not isinstance(receipt, dict):
        return False
    alias = receipt.get("alias")
    canonical = _canonical_alias(alias)
    if canonical is None:
        return False
    expected_cohort = "real" if canonical.startswith("R") else "synthetic"
    inputs, image, source = (receipt.get("inputs"), receipt.get("image"),
                             receipt.get("source"))
    reads = inputs.get("read_sha256") if isinstance(inputs, dict) else None
    if not isinstance(reads, dict) or set(reads) != {"R1", "R2"} or any(
            not SHA64.fullmatch(v) for v in reads.values()):
        return False
    if (receipt.get("schema") != runner.RECEIPT_SCHEMA
            or receipt.get("alias") != alias
            or receipt.get("cohort") != expected_cohort
            or receipt.get("status") not in REMAP_TERMINAL_STATUSES
            or receipt.get("qualification_claim") != "NONE"
            or receipt.get("de_novo") is not False
            or str(receipt.get("failure_reason") or "")
            in REMAP_INFRA_FAILURE_REASONS):
        return False
    registry_image = registry.get("image", {}) if isinstance(registry, dict) else {}
    expected_image = registry_image.get("sha256") or runner.IMAGE_ID
    expected_source = registry.get("source_commit") or runner.SOURCE_COMMIT
    if (not isinstance(image, dict) or image.get("id") != expected_image
            or image.get("digest") != runner.IMAGE_DIGEST
            or image.get("rebuilt") is not False
            or not isinstance(source, dict)
            or source.get("commit") != expected_source):
        return False
    one_case = runner.digest(sorted([(canonical, reads["R1"], reads["R2"])]))
    if (inputs.get("canonical_manifest_sha256") != one_case
            or inputs.get("paired_input_sha256") != runner.digest(reads)):
        return False
    reference = receipt.get("reference")
    if (not isinstance(reference, dict)
            or reference.get("panel_sha256") != PANEL
            or reference.get("truth_mounted") is not False):
        return False
    binding = dict(receipt)
    binding.pop("receipt_sha256", None)
    return receipt.get("receipt_sha256") == runner.digest(binding)


def _terminal_case(receipt, canonical, cohort, *, recovery=None):
    """Build one neutral evidence case, allowlisting only public identities."""
    inputs = receipt.get("inputs") or {}
    reads = inputs.get("read_sha256") or {}
    if set(reads) != {"R1", "R2"} or any(not SHA64.fullmatch(v)
                                       for v in reads.values()):
        raise ValueError("remap receipt lacks both original read hashes")
    pair = inputs.get("paired_input_sha256")
    if runner.digest(dict(reads)) != pair:
        raise ValueError("remap pair digest does not match its reads")
    # The receipt binds ONE canonical case; derive its manifest from the
    # exact read pair and alias instead of trusting the published string.
    one_case = runner.digest(sorted([(canonical, reads["R1"], reads["R2"])]))
    if inputs.get("canonical_manifest_sha256") != one_case:
        raise ValueError("remap one-case manifest does not match its reads")
    manifest = {"real": PHYSICAL_MANIFEST,
                "synthetic": V6_COHORT_SHA}[cohort]
    panel = (receipt.get("reference") or {}).get("panel_sha256")
    if panel != PANEL:
        raise ValueError("remap scoring panel pin drift")
    status = receipt.get("status")
    if status not in REMAP_TERMINAL_STATUSES:
        raise ValueError("remap receipt is not terminal")
    reason = str(receipt.get("failure_reason") or "")
    if reason in REMAP_INFRA_FAILURE_REASONS:
        # Infrastructure deferrals are preserved as receipts but are never
        # scientific evidence and never terminalize a case.
        return None
    diagnostics = receipt.get("diagnostics") or {}
    if not isinstance(diagnostics, dict):
        raise ValueError("remap diagnostics must be an object")
    score_origin = ("micall_final_max_reference_panel_v1" if cohort == "real"
                    else "micall_final_max_abundant_truths_balanced_v2")
    case = {
        "canonical_alias": canonical,
        "cohort": cohort,
        "canonical_manifest_sha256": manifest,
        "paired_input_sha256": pair,
        "read_sha256": dict(reads),
        "reference_panel_sha256": PANEL,
        "score_origin": score_origin,
        "binding_receipts": 3,
        "launcher_seconds": None,
        "original_receipt_sha256": receipt["receipt_sha256"],
        "source_commit": runner.SOURCE_COMMIT,
        "image_sha256": runner.IMAGE_ID,
        "outcome": "success" if status == "measured" else "failure",
    }
    if status == "measured":
        score = receipt.get("score")
        if not (type(score) in (int, float) and math.isfinite(score) and score >= 0):
            raise ValueError("measured remap receipt lacks a canonical score")
        # A measured case becomes public evidence only with its bound
        # in-container timing proof. Without it the case is deferred; an
        # unattested wall reading must never be presented as comparable
        # runtime, with or without a fabricated provenance hash.
        proof = _timing_proof(receipt)
        if proof is None:
            raise ValueError("measured remap receipt lacks a bound timing proof")
        seconds = timing.comparable_seconds({**proof, "seconds": receipt.get("seconds")})
        if seconds is None or not 0 < seconds <= runner.GUARD["wall_seconds"]:
            raise ValueError("measured remap receipt runtime is not attested")
        case["score"] = float(score)
        case["runtime_seconds"] = float(seconds)
        for key in timing.PROOF_KEYS:
            case[key] = proof[key]
    else:
        case["score"] = None
        case["failure_reason"] = reason or "unmeasured remap case"
    # Attested whole-container RAM only; launcher-group bytes are never
    # promoted to a comparable reading.
    if diagnostics.get("peak_ram_method") == (
            "container_process_tree_sampled_rss"
    ) and diagnostics.get("peak_ram_scope") == "whole_container_process_tree":
        case["peak_ram_method"] = diagnostics["peak_ram_method"]
        case["peak_ram_method_version"] = diagnostics.get(
            "peak_ram_method_version")
        case["peak_ram_scope"] = diagnostics["peak_ram_scope"]
        if isinstance(diagnostics.get("peak_ram_observed_mib"), (int, float)):
            case["peak_ram_observed_mib"] = diagnostics["peak_ram_observed_mib"]
    if recovery is not None:
        case["recovery_record_sha256"] = recovery
    if PRIVATE.search(json.dumps(case)):
        raise ValueError("private path reached public remap evidence")
    return case


def ingest_remap_receipts(*, root, evidence, registry=None):
    """Return (evidence copy, change records) with new remap cases admitted."""
    root = Path(root)
    if evidence.get("schema") != display.ROWS_SCHEMA and "assemblers" not in evidence:
        raise ValueError("unsupported assembler evidence document")
    result = copy.deepcopy(evidence)
    assemblers = {item["id"]: item for item in result["assemblers"]}
    if display.TOOL_ID not in assemblers:
        raise ValueError("public evidence lacks the remap comparator")
    arm = assemblers[display.TOOL_ID]
    if registry is None:
        registry_path = root / REMAP_REGISTRY_NAME
        if registry_path.is_file():
            registry = json.loads(registry_path.read_bytes())
    registry = registry or {}
    receipt_dir = root / REMAP_RECEIPT_DIR
    changes = []
    if not receipt_dir.is_dir():
        return result, changes
    for path in sorted(receipt_dir.glob("*.json")):
        try:
            receipt = json.loads(path.read_bytes())
        except (OSError, ValueError, UnicodeError):
            continue
        raw_alias = receipt.get("alias")
        canonical = _canonical_alias(raw_alias) or (
            raw_alias if isinstance(raw_alias, str) else "")
        if not _verify_receipt(receipt, registry):
            # Preserve the immutable receipt on the scheduler side, never
            # turn an unbound or infrastructure-only outcome into science.
            changes.append(("deferred", canonical))
            continue
        if canonical in PRESERVED_ALIASES:
            changes.append(("preserved", canonical))
            continue
        try:
            case = _terminal_case(receipt, canonical,
                                  "real" if canonical.startswith("R")
                                  else "synthetic")
        except ValueError:
            # An unbindable or infrastructure-only receipt is retained on the
            # scheduler side but never becomes public evidence.
            changes.append(("deferred", canonical))
            continue
        if case is None:
            changes.append(("deferred", canonical))
            continue
        cases = arm.setdefault("cases", [])
        existing = next((item for item in cases if item.get("canonical_alias")
                         == canonical), None)
        if existing is not None:
            if existing.get("original_receipt_sha256") == receipt["receipt_sha256"]:
                changes.append(("unchanged", canonical))
                continue
            prior = existing.get("failure_reason")
            if (existing.get("outcome") != "failure" or not prior
                    or case.get("outcome") != "success"):
                raise ValueError("conflicting remap evidence for " + canonical)
            case["prior_failure_receipt_sha256"] = existing[
                "original_receipt_sha256"]
            cases.remove(existing)
            changes.append(("measured", canonical))
        else:
            changes.append(("added", canonical))
        cases.append(case)
    return result, changes
