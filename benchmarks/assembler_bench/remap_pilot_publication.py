"""Prepare a measured remap pilot for publication without publishing it.

The guarded pilot CLI writes immutable receipts and terminal reports. Turning
one of those receipts into a public Assembler Bench row is a separate operator
decision. This module does the offline part of that decision: it archives any
legacy shared-image observation, folds genuine terminal receipts into a copy
of the public report through the reviewed cohort-publication path, and proves
that every decision input and every non-remap byte is unchanged.

It never writes published site data, never launches a container or MiCall,
never mounts truth or a scoring panel, and never changes a qualification gate
or denominator. The returned artifact carries ``published_here: false``.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path

from . import current_inputs
from . import current_validation_v2
from . import public_view
from . import px_timing_semantics as timing
from . import remap_cohort_publication as cohort
from . import remap_diagnostic as display
from . import remap_guarded_exec as gexec
from . import remap_legacy_archive as legacy
from . import remap_runner as runner

SCHEMA = "ivanka.remap.pilot-measured-publication.v1"
PUBLISHED_NAMES = ("runs.json", "assembler-evidence.json")


def digest(payload) -> str:
    """Canonical SHA-256 used for the invariance proofs."""
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def non_remap_view(report):
    """Decision-bearing measurements with every remap trace removed.

    Merging a first remap row normalizes structural containers (roster,
    dominance matrix, delivery list) without changing another arm. Comparing
    those containers would report a false drift, so the proof compares the
    identities and every non-remap score, runtime, failure and outcome. The
    cohort-publication path separately proves the decision view and PSI.
    """
    view = {"psi": copy.deepcopy(report.get("psi", {})), "runs": []}
    for run in report.get("runs", []):
        samples = []
        for sample in run.get("samples", []):
            samples.append({
                "alias": sample.get("alias"),
                "outcome": sample.get("outcome"),
                "score": {key: value for key, value in
                          (sample.get("score") or {}).items()
                          if key != display.TOOL_ID},
                "seconds": {key: value for key, value in
                            (sample.get("seconds") or {}).items()
                            if key != display.TOOL_ID},
                "failures": [item for item in sample.get("failures", [])
                             if item != display.TOOL_ID],
            })
        view["runs"].append({
            "cohort": run.get("cohort"),
            "id": run.get("id"),
            "expected_sample_count": run.get("expected_sample_count"),
            "sample_count": run.get("sample_count"),
            "tools": [tool for tool in run.get("tools", [])
                      if tool != display.TOOL_ID],
            "images": {key: value for key, value in
                       (run.get("images") or {}).items()
                       if key != display.TOOL_ID},
            "samples": samples,
        })
    return view


def _load(path):
    return json.loads(Path(path).read_bytes())


def _registry(plan):
    """Build the additive diagnostic registry from the pinned plan."""
    return {
        "schema": display.REGISTRY_SCHEMA,
        "tool_id": display.TOOL_ID,
        "label": display.LABEL,
        "method_kind": display.METHOD_KIND,
        "de_novo": False,
        "invocation": "micall analyze sample --all_projects --keep_scratch",
        "image": {"sha256": runner.IMAGE_ID, "reuse": "frozen-clinical-base"},
        "source_commit": runner.SOURCE_COMMIT,
        "frozen_master_commit": runner.SOURCE_COMMIT,
        "reference_panel_sha256": runner.PANEL_SHA256,
        "inputs": {"real": plan["inputs"]["canonical_manifest_sha256"]},
        "guard": {
            "max_wall_seconds": runner.GUARD["wall_seconds"],
            "max_rss_bytes": runner.GUARD["rss_limit_bytes"],
            "cpu_allocation": runner.GUARD["cpu_allocation"],
            "exclusive_execution_slot": True,
            "kernel_enforcement": runner.GUARD["kernel_enforcement"],
            "minimum_free_bytes": runner.GUARD["minimum_free_bytes"],
        },
        "acceptance_effect": "none",
        "enabled": True,
    }


def _check_receipt(receipt):
    """Fail closed unless this is one authentic, measured, diagnostic row."""
    if not isinstance(receipt, dict):
        raise ValueError("receipt is not an object")
    expected = {key: value for key, value in receipt.items()
                if key != "receipt_sha256"}
    if receipt.get("receipt_sha256") != runner.digest(expected):
        raise ValueError("receipt digest drift")
    if (receipt.get("status") != "measured"
            or receipt.get("qualification_claim") != "NONE"
            or receipt.get("de_novo") is not False
            or receipt.get("method") != runner.METHOD_KIND
            or receipt.get("image", {}).get("id") != runner.IMAGE_ID
            or receipt.get("image", {}).get("digest") != runner.IMAGE_DIGEST):
        raise ValueError("receipt is not a genuine measured diagnostic row")
    if (receipt.get("reference", {}).get("truth_mounted") is not False
            or receipt.get("reference", {}).get("synthetic_truth_mounted")
            is not False
            or receipt.get("reference", {}).get("scoring_panel_mounted")
            is not False):
        raise ValueError("truth or panel was mounted during the pilot")


def normalize_published_remap(evidence, report):
    """Normalize a measured remap arm without touching any scored value.

    Only two presentation fields are added: an assembler status consistent
    with its measured case, and a canonical ``receipt_sha256`` linkage when
    the row already carries the same value as ``original_receipt_sha256``.
    A legacy shared-image receipt is never promoted and no score, runtime,
    failure, diagnostic or decision input is changed.
    """
    result_evidence = copy.deepcopy(evidence)
    result_report = copy.deepcopy(report)
    for entry in result_evidence.get("assemblers", []):
        if entry.get("id") != display.TOOL_ID:
            continue
        cases = entry.get("cases", [])
        if any(case.get("outcome") == "success"
               and type(case.get("score")) in (int, float)
               for case in cases if not legacy.legacy_case(case)):
            entry["status"] = "measured"
        for case in cases:
            if legacy.legacy_case(case):
                continue
            canonical = case.get("original_receipt_sha256")
            if (canonical and "receipt_sha256" not in case
                    and len(canonical) == 64
                    and all(char in "0123456789abcdef" for char in canonical)):
                case["receipt_sha256"] = canonical
    for run in result_report.get("runs", []):
        for sample in run.get("samples", []):
            arm = (sample.get("measurement_evidence") or {}).get(
                display.TOOL_ID)
            if not isinstance(arm, dict) or legacy.legacy_measurement(
                    sample, run.get("cohort")):
                continue
            canonical = arm.get("original_receipt_sha256")
            if (canonical and "receipt_sha256" not in arm
                    and len(canonical) == 64
                    and all(char in "0123456789abcdef" for char in canonical)):
                arm["receipt_sha256"] = canonical
    # Decision-bearing measurements must be byte-identical.
    if digest(non_remap_view(result_report)) != digest(
            non_remap_view(report)):
        raise ValueError("normalization changed a non-remap measurement")
    return result_evidence, result_report


def evidence_case(receipt, original_binding, timing_path, cohort_name=None):
    """Derive a public evidence case solely from genuine pilot records.

    The binding count is the number of independent source-hash attestations
    actually present: separately pinned read mates, the frozen reference
    panel and the complete in-container timing proof. No count is invented.
    """
    _check_receipt(receipt)
    raw = Path(timing_path).read_bytes()
    record = json.loads(raw)
    timing_sha = hashlib.sha256(raw).hexdigest()
    if (record.get("timing_origin") != timing.ORIGIN
            or record.get("exit_code") != 0
            or record.get("seconds") != receipt.get("seconds")
            or timing_sha != receipt["diagnostics"].get("timing_sha256")):
        raise ValueError("timing record does not bind to the receipt")
    cohort = cohort_name or receipt["cohort"]
    if cohort not in ("real", "synthetic"):
        raise ValueError("unsupported remap cohort")
    physical = cohort == "real"
    manifest = (current_inputs.PHYSICAL_MANIFEST if physical
                else current_validation_v2.V6_COHORT_SHA)
    score_origin = (public_view.PHYSICAL_SCORE if physical
                    else public_view.SYNTHETIC_SCORE)
    bound_manifest = (original_binding.get("physical_manifest_sha256")
                      if physical else original_binding.get(
                          "synthetic_cohort_sha256",
                          original_binding.get("physical_manifest_sha256")))
    reads = receipt["inputs"]["read_sha256"]
    if (original_binding.get("original_manifest_sha256")
            != gexec.ORIGINAL_MANIFEST_SHA256
            or bound_manifest != manifest
            or original_binding.get("read_sha256") != reads
            or original_binding.get("source_verified") is not True):
        raise ValueError("original input binding does not match the receipt")
    checks = 0
    if bound_manifest == manifest:
        checks += 1
    if isinstance(reads, dict) and set(reads) == {"R1", "R2"}:
        checks += 1
    if physical:
        if receipt["reference"]["panel_sha256"] != current_inputs.PANEL:
            raise ValueError("reference panel pin drift")
        checks += 1
    if timing.attested({
            "timing_origin": record["timing_origin"],
            "timing_method_version": timing.METHOD_VERSION,
            "timer_source_sha256": timing.TIMER_SOURCE_SHA256,
            "timing_file_sha256": timing_sha}):
        checks += 1
    if checks < 3:
        raise ValueError("case lacks independent source-hash binding")
    return {
        "canonical_alias": receipt["alias"],
        "cohort": cohort,
        "canonical_manifest_sha256": bound_manifest,
        "paired_input_sha256": receipt["inputs"]["paired_input_sha256"],
        "read_sha256": reads,
        "reference_panel_sha256": receipt["reference"]["panel_sha256"],
        "binding_receipts": checks,
        "score": receipt["score"],
        "score_origin": score_origin,
        "outcome": "success",
        "launcher_seconds": None,
        "runtime_seconds": receipt["seconds"],
        "timing_origin": record["timing_origin"],
        "timing_method_version": timing.METHOD_VERSION,
        "timer_source_sha256": timing.TIMER_SOURCE_SHA256,
        "timing_file_sha256": timing_sha,
        "receipt_sha256": receipt["receipt_sha256"],
        "image_sha256": receipt["image"]["id"],
        "frozen_master_commit": receipt["source"]["commit"],
        "invocation_sha256": runner.INVOCATION_SHA256,
        "conseq_csv_sha256": receipt["outputs"]["conseq_csv_sha256"],
        "peak_ram_observed_mib": receipt["diagnostics"][
            "peak_ram_observed_mib"],
        "diagnostics": copy.deepcopy(receipt["diagnostics"]),
    }


def _bind_timing_evidence(report, case):
    """Carry the attested timing proof into the joined remap evidence row."""
    alias = case["canonical_alias"]
    for run in report.get("runs", []):
        target = ("R-" + alias if run.get("cohort") == "combined"
                  and alias.startswith("R") else alias)
        sample = next((item for item in run.get("samples", [])
                       if item.get("alias") == target), None)
        if sample is None:
            continue
        item = sample.setdefault("measurement_evidence", {}).setdefault(
            display.TOOL_ID, {})
        for key in ("runtime_seconds", *timing.PROOF_KEYS,
                    "peak_ram_observed_mib"):
            item[key] = case[key]


def _with_evidence_case(evidence, case):
    """Add or idempotently refresh one genuine remap case in evidence."""
    result = copy.deepcopy(evidence)
    entry = next((item for item in result.get("assemblers", [])
                  if item.get("id") == display.TOOL_ID), None)
    if entry is None:
        raise ValueError("remap assembler is absent from the evidence roster")
    cases = [item for item in entry.get("cases", [])
             if item.get("canonical_alias") != case["canonical_alias"]]
    cases.append(copy.deepcopy(case))
    entry["cases"] = sorted(cases, key=lambda item: item["canonical_alias"])
    entry["status"] = "measured"
    return result


def prepare(*, site_data, receipts, plans, run_id, cohort_name="real",
            evidence_case_data=None):
    """Return a ready-to-apply measured publication artifact.

    ``site_data`` is read only. ``receipts`` and ``plans`` are the genuine
    terminal pilot records. The caller remains responsible for the public
    write; this function never performs one.
    """
    site_data = Path(site_data)
    if not all((site_data / name).is_file() for name in PUBLISHED_NAMES):
        raise ValueError("published site data is not present")
    if not receipts or len(receipts) != len(plans):
        raise ValueError("receipt/plan delivery mismatch")
    for receipt in receipts:
        _check_receipt(receipt)
    evidence = _load(site_data / "assembler-evidence.json")
    report = _load(site_data / "runs.json")

    # Historical shared-image observations are private evidence: archive and
    # remove them before a base-image remap row may be folded in.
    evidence, report, archived = legacy.remove_legacy(evidence, report)
    if any(legacy.legacy_measurement(sample, run.get("cohort"))
           for run in report.get("runs", [])
           for sample in run.get("samples", [])):
        raise ValueError("legacy remap observation survived archival")
    non_remap_before = digest(non_remap_view(report))
    evidence_before = copy.deepcopy(evidence)
    psi_before = copy.deepcopy(report.get("psi", {}))

    artifact = cohort.build_cohort_publication(
        report=report, registry=_registry(plans[0]),
        deliveries={cohort_name: {"run_id": run_id, "receipts": receipts,
                                  "plans": plans}})
    merged = artifact["report"]
    if digest(non_remap_view(merged)) != non_remap_before:
        raise ValueError("measured publication changed a non-remap byte")
    published_evidence = evidence
    if evidence_case_data is not None:
        _bind_timing_evidence(merged, evidence_case_data)
        published_evidence = _with_evidence_case(evidence,
                                                 evidence_case_data)
        # Prove the evidence delta is exactly the one remap case and its
        # roster status; every other assembler and cohort is byte-identical.
        reverted = copy.deepcopy(published_evidence)
        remap_entry = next(item for item in reverted["assemblers"]
                           if item["id"] == display.TOOL_ID)
        remap_entry["cases"] = [case for case in remap_entry["cases"]
                                if case.get("canonical_alias")
                                != evidence_case_data["canonical_alias"]]
        remap_entry["status"] = "pending"
        if reverted != evidence_before:
            raise ValueError("evidence delta is not the single remap case")
    if merged.get("psi", {}) != psi_before:
        raise ValueError("measured publication changed PSI")
    if not (artifact["invariance_proven"] and artifact["psi_unchanged"]):
        raise ValueError("qualification invariance not proven")

    return {
        "schema": SCHEMA,
        "qualification_claim": "NONE",
        "diagnostic_only": True,
        "executed_here": False,
        "published_here": False,
        "non_remap_digest": non_remap_before,
        "evidence_digest": digest(evidence_before),
        "report": merged,
        "evidence": published_evidence,
        "archived_legacy": archived,
        "proof": {key: artifact[key] for key in (
            "qualification_view_digest", "psi_unchanged",
            "invariance_proven", "case_count", "cohorts")},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-data", required=True,
                        help="read-only site/bench/data directory")
    parser.add_argument("--receipt", action="append", required=True)
    parser.add_argument("--plan", action="append", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--cohort", default="real")
    parser.add_argument("--original-binding", help="guarded-execution.json")
    parser.add_argument("--timing", help="in-container timing.json")
    parser.add_argument("--output", required=True,
                        help="artifact path; must be outside site data")
    args = parser.parse_args(argv)
    if bool(args.original_binding) != bool(args.timing):
        raise ValueError("original binding and timing must be supplied together")
    site = Path(args.site_data).resolve()
    output = Path(args.output).resolve()
    if output.parent == site or site in output.parents:
        raise ValueError("artifact output must not be inside site data")
    published_before = {name: (site / name).read_bytes()
                        for name in PUBLISHED_NAMES}
    receipts = [_load(path) for path in args.receipt]
    case = None
    if args.original_binding:
        binding = _load(args.original_binding)
        binding = binding.get("original_input_binding", binding)
        case = evidence_case(receipts[0], binding, args.timing)
    artifact = prepare(
        site_data=site, receipts=receipts,
        plans=[_load(path) for path in args.plan], run_id=args.run_id,
        cohort_name=args.cohort, evidence_case_data=case)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(artifact, sort_keys=True, indent=2) + "\n")
    for name, original in published_before.items():
        if (site / name).read_bytes() != original:
            raise ValueError("published data was mutated")
    print(json.dumps({"artifact": str(output),
                      "artifact_sha256": digest(artifact),
                      "published_here": False,
                      "qualification_claim": "NONE"}, sort_keys=True))


if __name__ == "__main__":
    main()
