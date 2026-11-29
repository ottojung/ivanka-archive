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

from . import remap_cohort_publication as cohort
from . import remap_diagnostic as display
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


def prepare(*, site_data, receipts, plans, run_id, cohort_name="real"):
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
    evidence_before = digest(evidence)
    psi_before = copy.deepcopy(report.get("psi", {}))

    artifact = cohort.build_cohort_publication(
        report=report, registry=_registry(plans[0]),
        deliveries={cohort_name: {"run_id": run_id, "receipts": receipts,
                                  "plans": plans}})
    merged = artifact["report"]
    if digest(non_remap_view(merged)) != non_remap_before:
        raise ValueError("measured publication changed a non-remap byte")
    if digest(evidence) != evidence_before:
        raise ValueError("measured publication changed assembler evidence")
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
        "evidence_digest": evidence_before,
        "report": merged,
        "evidence": evidence,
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
    parser.add_argument("--output", required=True,
                        help="artifact path; must be outside site data")
    args = parser.parse_args(argv)
    site = Path(args.site_data).resolve()
    output = Path(args.output).resolve()
    if output.parent == site or site in output.parents:
        raise ValueError("artifact output must not be inside site data")
    published_before = {name: (site / name).read_bytes()
                        for name in PUBLISHED_NAMES}
    artifact = prepare(
        site_data=site, receipts=[_load(path) for path in args.receipt],
        plans=[_load(path) for path in args.plan], run_id=args.run_id,
        cohort_name=args.cohort)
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
