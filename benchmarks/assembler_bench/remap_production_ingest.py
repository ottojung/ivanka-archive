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
import csv
import hashlib
import json
import math
import re
from pathlib import Path

from benchmarks.milestone198 import MANIFEST_SHA256 as PHYSICAL_MANIFEST_PIN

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
SYNTHETIC_COHORT = Path(__file__).resolve().parents[1] / (
    "expanded/references/mixed-464-v6-cohort.json")
SYNTHETIC_COHORT_SHA256 = V6_COHORT_SHA
PHYSICAL_COUNT = 198
SYNTHETIC_COUNT = 464
R001_RECOVERED_RECEIPT_SHA256 = (
    "c9c68ba8ec9d924e6d59bfe9d7dfff999bc5c6211ff0ee2a8e5ecdcbe8e2a3f8")
R001_RECOVERED_RECORD_SHA256 = (
    "78ff052721499af9c1129d62e14b22d6bce000f8ac7353f4a5b5b33dff64e263")


def _digest(payload):
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_alias(alias):
    """Return the canonical case identity of a scheduler or legacy alias."""
    match = ALIAS.fullmatch(alias) if isinstance(alias, str) else None
    return match.group(1) if match else None


def _alias_range(canonical):
    if not isinstance(canonical, str):
        return False
    if canonical.startswith("R"):
        return 1 <= int(canonical[1:]) <= PHYSICAL_COUNT
    if canonical.startswith("H"):
        return 1 <= int(canonical[1:]) <= SYNTHETIC_COUNT
    return False


def _synthetic_index():
    if _sha256_file(SYNTHETIC_COHORT) != SYNTHETIC_COHORT_SHA256:
        raise ValueError("original v6 synthetic cohort SHA256 changed")
    payload = json.loads(SYNTHETIC_COHORT.read_bytes())
    cases = payload.get("cases", [])
    if len(cases) != SYNTHETIC_COUNT or len({c.get("id") for c in cases}) != SYNTHETIC_COUNT:
        raise ValueError("original v6 cohort is not the 464-case cohort")
    index = {}
    for rank, case in enumerate(sorted(cases, key=lambda row: row["id"]), 1):
        alias = f"H{rank:03d}"
        sha = case.get("sha256", {})
        reads = {"R1": sha.get("reads/R1.fastq.gz"),
                 "R2": sha.get("reads/R2.fastq.gz")}
        if any(not isinstance(v, str) or not SHA64.fullmatch(v) for v in reads.values()):
            raise ValueError("synthetic cohort read hashes missing")
        manifest = runner.digest(sorted([(alias, reads["R1"], reads["R2"])]))
        index[alias] = {
            "cohort": "synthetic",
            "read_sha256": reads,
            "paired_input_sha256": runner.digest(reads),
            "canonical_manifest_sha256": manifest,
            "source_id": case["id"],
        }
    return index


def _physical_index(real_data):
    """Build physical case index from canonical manifest + readback.

    Non-canonical or missing real_data means physical remap receipts cannot be
    independently bound; return empty so they are deferred fail-closed.
    """
    if real_data is None:
        return {}
    manifest_path = Path(real_data) / "manifest.tsv"
    if not manifest_path.is_file():
        return {}
    try:
        if _sha256_file(manifest_path) != PHYSICAL_MANIFEST_PIN:
            return {}
        with manifest_path.open(newline="") as stream:
            rows = list(csv.DictReader(stream, delimiter="\t"))
        if (len(rows) != PHYSICAL_COUNT
                or len({r.get("sample") for r in rows}) != PHYSICAL_COUNT):
            return {}
    except (OSError, ValueError, csv.Error, UnicodeError):
        return {}
    index = {}
    for rank, row in enumerate(sorted(rows, key=lambda item: item["sample"]), 1):
        alias = f"R{rank:03d}"
        sample = row["sample"]
        if "r1" in row and "r2" in row:
            r1 = Path(real_data) / row["r1"]
            r2 = Path(real_data) / row["r2"]
        else:
            folder = Path(real_data) / "samples" / sample
            r1 = folder / (sample + "_L001_R1_001.fastq.gz")
            r2 = folder / (sample + "_L001_R2_001.fastq.gz")
        if not r1.is_file() or not r2.is_file():
            raise ValueError("physical case readback missing for " + alias)
        reads = {"R1": _sha256_file(r1), "R2": _sha256_file(r2)}
        manifest = runner.digest(sorted([(alias, reads["R1"], reads["R2"])]))
        index[alias] = {
            "cohort": "real",
            "read_sha256": reads,
            "paired_input_sha256": runner.digest(reads),
            "canonical_manifest_sha256": manifest,
            "source_id": sample,
        }
    return index

def canonical_case_index(real_data=None):
    """Independent 662-case readback pinned to canonical cohort sources."""
    index = _synthetic_index()
    index.update(_physical_index(real_data))
    return index


def _normalize_timing_proof(source, *, seconds=None):
    """Accept a complete, receipt-bound timing proof without fabrication."""
    if not isinstance(source, dict):
        return None
    proof = timing.timing_fields(source)
    if proof:
        return proof
    # PR611 b5268d82 forwards timing_origin and timing_sha256 (exact timing
    # file digest) in receipt diagnostics. Accept this compact authentic form
    # only when it binds to the pinned in-container origin and the file hash
    # matches a canonical in-container timing record for the claimed seconds.
    origin = source.get(timing.ORIGIN_KEY)
    file_hash = source.get(timing.FILE_KEY, source.get("timing_sha256"))
    if origin != timing.ORIGIN or not isinstance(file_hash, str) \
            or not SHA64.fullmatch(file_hash):
        return None
    def _raw_seconds(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if not math.isfinite(value) or value <= 0:
            return None
        return float(value)
    sec = _raw_seconds(seconds)
    if sec is None:
        sec = _raw_seconds(source.get("seconds"))
    if sec is None or sec > runner.GUARD["wall_seconds"]:
        return None
    candidates = [sec]
    if sec.is_integer():
        candidates.append(int(sec))
    matched = False
    for s in candidates:
        blob = json.dumps({"timing_origin": timing.ORIGIN, "exit_code": 0,
                           "seconds": s}, sort_keys=True).encode()
        if timing.sha256_bytes(blob) == file_hash:
            matched = True
            break
    if not matched:
        return None
    normalized = {
        timing.ORIGIN_KEY: timing.ORIGIN,
        timing.VERSION_KEY: timing.METHOD_VERSION,
        timing.TIMER_KEY: timing.TIMER_SOURCE_SHA256,
        timing.FILE_KEY: file_hash,
    }
    return normalized if timing.attested(normalized) else None


def _timing_proof(receipt):
    seconds = receipt.get("seconds") if isinstance(receipt, dict) else None
    for source in (receipt, receipt.get("diagnostics")):
        proof = _normalize_timing_proof(source, seconds=seconds)
        if proof:
            return proof
    return None


def _valid_resource(resource):
    return isinstance(resource, dict) and not isinstance(resource, bool)


def _verify_receipt(receipt, registry, case_index):
    """Independently bind a complete receipt to an exact canonical case."""
    if not isinstance(receipt, dict):
        return False
    alias = receipt.get("alias")
    canonical = _canonical_alias(alias)
    if canonical is None or not _alias_range(canonical):
        return False
    expected = case_index.get(canonical)
    if not isinstance(expected, dict):
        return False
    expected_cohort = expected["cohort"]
    if expected_cohort != ("real" if canonical.startswith("R") else "synthetic"):
        return False
    inputs = receipt.get("inputs")
    image = receipt.get("image")
    source = receipt.get("source")
    reference = receipt.get("reference")
    diagnostics = receipt.get("diagnostics")
    resource = receipt.get("resource")
    guard_receipt = receipt.get("guard_receipt")
    if not isinstance(inputs, dict) or not isinstance(diagnostics, dict):
        return False
    reads = inputs.get("read_sha256")
    if not isinstance(reads, dict) or set(reads) != {"R1", "R2"} or any(
            not isinstance(v, str) or not SHA64.fullmatch(v) for v in reads.values()):
        return False
    if reads != expected["read_sha256"]:
        return False
    if (receipt.get("schema") != runner.RECEIPT_SCHEMA
            or receipt.get("cohort") != expected_cohort
            or receipt.get("status") not in REMAP_TERMINAL_STATUSES
            or receipt.get("qualification_claim") != "NONE"
            or receipt.get("de_novo") is not False
            or not isinstance(receipt.get("run_id"), str)
            or not receipt["run_id"]
            or not isinstance(receipt.get("attempt_id"), str)
            or not receipt["attempt_id"]
            or receipt.get("method") != runner.METHOD_KIND
            or receipt.get("invocation") != runner.INVOCATION
            or not isinstance(receipt.get("argv_sha256"), str)
            or not SHA64.fullmatch(receipt["argv_sha256"])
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
    if inputs.get("paired_input_sha256") != expected["paired_input_sha256"]:
        return False
    if inputs.get("canonical_manifest_sha256") != expected["canonical_manifest_sha256"]:
        return False
    if not isinstance(reference, dict) or reference.get("truth_mounted") is not False:
        return False
    panel_role = reference.get("panel_role")
    if expected_cohort == "real":
        if (reference.get("panel_sha256") != PANEL
                or panel_role != "post_hoc_scoring_panel_only_never_mounted"):
            return False
    else:
        # Synthetic scoring is posthoc balanced against hidden truth, not the
        # physical reference panel. The plan may carry the panel provenance pin
        # (never mounted), but a measured synthetic receipt must bind a truth
        # hash in its posthoc scoring metadata.
        if reference.get("panel_sha256") not in (None, "", PANEL):
            return False
        if panel_role not in (None, "", "post_hoc_scoring_panel_only_never_mounted"):
            return False
        if reference.get("synthetic_truth_mounted") not in (None, False):
            return False
    # Guard/source/ref/schema fields must be present and strict.
    if not isinstance(receipt.get("guard_bounds"), dict):
        return False
    for key, value in runner.GUARD.items():
        if receipt["guard_bounds"].get(key) != value:
            return False
    if not isinstance(guard_receipt, dict) or not isinstance(resource, dict):
        return False
    outputs = receipt.get("outputs")
    if not isinstance(outputs, dict):
        return False
    status = receipt.get("status")
    if status == "measured":
        score = receipt.get("score")
        seconds = receipt.get("seconds")
        if not (type(score) in (int, float) and not isinstance(score, bool)
                and math.isfinite(score) and score >= 0):
            return False
        if not (type(seconds) in (int, float) and not isinstance(seconds, bool)
                and math.isfinite(seconds) and 0 < seconds <= runner.GUARD["wall_seconds"]):
            return False
        if not isinstance(outputs.get("conseq_csv_sha256"), str) \
                or not SHA64.fullmatch(outputs["conseq_csv_sha256"]):
            return False
        if not _valid_resource(resource):
            return False
        if _timing_proof(receipt) is None:
            return False
        posthoc = outputs.get("posthoc_scoring")
        if not isinstance(posthoc, dict):
            return False
        if expected_cohort == "real":
            if posthoc.get("method") != "best_final_max_contig_local_alignment_over_reference_panel":
                return False
            if posthoc.get("reference_panel_sha256") != PANEL:
                return False
        else:
            if posthoc.get("method") != "micall_final_max_abundant_truths_balanced_v2":
                return False
            truth_sha = posthoc.get("truth_sha256")
            if not isinstance(truth_sha, str) or not SHA64.fullmatch(truth_sha):
                return False
    else:
        if receipt.get("score") is not None or receipt.get("seconds") is not None:
            return False
        if not isinstance(receipt.get("failure_reason"), str) \
                or not receipt["failure_reason"].strip():
            return False
    binding = dict(receipt)
    binding.pop("receipt_sha256", None)
    return receipt.get("receipt_sha256") == runner.digest(binding)


def _terminal_case(receipt, canonical, expected, *, recovery=None):
    """Build one neutral evidence case, allowlisting only public identities."""
    inputs = receipt["inputs"]
    reads = inputs["read_sha256"]
    pair = inputs["paired_input_sha256"]
    cohort = expected["cohort"]
    manifest = {"real": PHYSICAL_MANIFEST,
                "synthetic": V6_COHORT_SHA}[cohort]
    status = receipt["status"]
    reason = str(receipt.get("failure_reason") or "")
    if reason in REMAP_INFRA_FAILURE_REASONS:
        return None
    diagnostics = dict(receipt.get("diagnostics") or {})
    score_origin = ("micall_final_max_reference_panel_v1" if cohort == "real"
                    else "micall_final_max_abundant_truths_balanced_v2")
    case = {
        "canonical_alias": canonical,
        "cohort": cohort,
        "canonical_manifest_sha256": manifest,
        "paired_input_sha256": pair,
        "read_sha256": dict(reads),
        "score_origin": score_origin,
        "binding_receipts": 3,
        "launcher_seconds": None,
        "original_receipt_sha256": receipt["receipt_sha256"],
        "source_commit": runner.SOURCE_COMMIT,
        "image_sha256": runner.IMAGE_ID,
        "outcome": "success" if status == "measured" else "failure",
    }
    if cohort == "real":
        case["reference_panel_sha256"] = PANEL
    else:
        # Synthetic remap is scored posthoc against hidden-truth balanced
        # panel, not the physical reference panel. Preserve the cohort's
        # canonical manifest pin and emit the truth pin.
        case["reference_panel_sha256"] = None
        posthoc = (receipt.get("outputs") or {}).get("posthoc_scoring") or {}
        truth_sha = posthoc.get("truth_sha256")
        if isinstance(truth_sha, str) and SHA64.fullmatch(truth_sha):
            case["truth_sha256"] = truth_sha
    if status == "measured":
        score = receipt["score"]
        proof = _timing_proof(receipt)
        seconds = timing.comparable_seconds({**proof, "seconds": receipt.get("seconds")})
        if proof is None or seconds is None or not 0 < seconds <= runner.GUARD["wall_seconds"]:
            raise ValueError("measured remap receipt lacks a bound timing proof")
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


def ingest_remap_receipts(*, root, evidence, registry=None, real_data=None,
                          case_index=None):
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
    if case_index is None:
        try:
            case_index = canonical_case_index(real_data)
        except (OSError, ValueError, TypeError, KeyError, UnicodeError) as exc:
            return result, [("deferred", f"case-index:{type(exc).__name__}")]
    receipt_dir = root / REMAP_RECEIPT_DIR
    changes = []
    if not receipt_dir.is_dir():
        return result, changes
    for path in sorted(receipt_dir.glob("*.json")):
        file_canonical = _canonical_alias(path.stem)
        if file_canonical is None or not _alias_range(file_canonical):
            changes.append(("deferred", path.stem))
            continue
        try:
            try:
                receipt = json.loads(path.read_bytes())
            except (OSError, ValueError, UnicodeError):
                changes.append(("deferred", file_canonical))
                continue
            if not isinstance(receipt, dict):
                changes.append(("deferred", file_canonical))
                continue
            raw_alias = receipt.get("alias")
            canonical = _canonical_alias(raw_alias)
            if canonical is None or not _alias_range(canonical) or canonical != file_canonical:
                changes.append(("deferred", file_canonical))
                continue
            expected = case_index.get(canonical)
            if expected is None:
                changes.append(("deferred", canonical))
                continue
            try:
                verified = _verify_receipt(receipt, registry, case_index)
            except (TypeError, ValueError, KeyError, AttributeError):
                verified = False
            if not verified:
                changes.append(("deferred", canonical))
                continue
            cases = arm.setdefault("cases", [])
            existing = next((item for item in cases if item.get("canonical_alias")
                             == canonical), None)
            # Preserve an authentic recovered/published row only when the existing
            # evidence is itself verified recovery evidence bound to the same
            # canonical case. Never preserve by alias name alone.
            if existing is not None and isinstance(existing, dict):
                same_case = (
                    existing.get("canonical_alias") == canonical
                    and existing.get("paired_input_sha256") == expected["paired_input_sha256"]
                    and (existing.get("read_sha256") or {}) == expected["read_sha256"]
                    and existing.get("canonical_manifest_sha256") == {
                        "real": PHYSICAL_MANIFEST, "synthetic": V6_COHORT_SHA}
                    [expected["cohort"]])
                if same_case and (
                        existing.get("original_receipt_sha256")
                        == R001_RECOVERED_RECEIPT_SHA256
                        and existing.get("recovery_record_sha256")
                        == R001_RECOVERED_RECORD_SHA256):
                    changes.append(("preserved", canonical))
                    continue
            try:
                case = _terminal_case(receipt, canonical, expected)
            except (ValueError, TypeError, KeyError):
                changes.append(("deferred", canonical))
                continue
            if case is None:
                changes.append(("deferred", canonical))
                continue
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
        except Exception:
            # A malformed or unexpected receipt must never freeze publication.
            changes.append(("deferred", file_canonical))
    return result, changes
