"""Cohort-scale publication boundary for the reference-based remap diagnostic.

Single-case execution belongs to the controller and its CLI. This module only
folds already-attested terminal receipts from a whole cohort (or a pilot
subset) into the public Assembler Bench report, and proves that the decision
inputs are byte-identical with and without the diagnostic arms. It never
launches MiCall, never mounts truth or a panel into an assembler, never edits
published data, and never changes a qualification gate or denominator.
"""

import argparse
import copy
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from assembler_bench import current_publish
from assembler_bench import remap_diagnostic as display
from assembler_bench import remap_pilot_controller as ctl
from assembler_bench import remap_runner as runner
from assembler_bench import site_build

COHORT_SCHEMA = "ivanka.remap-diagnostic.cohort-publication.v1"
PUBLICATION_SCHEMA = "ivanka.remap-diagnostic.receipt-publication.v1"
COHORTS = ("real", "synthetic")


def _digest(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _decision_view(report):
    """Decision-bearing content of a report, ignoring empty label containers.

    Merging a diagnostic arm creates empty maps for tool labels and evidence;
    those maps carry no measurement or decision, so they are pruned before the
    with/without-remap comparison. Every non-empty field is compared exactly.
    """
    def prune(value):
        if isinstance(value, dict):
            result = {key: prune(item) for key, item in value.items()}
            return {key: item for key, item in result.items()
                    if item != {} and item != []}
        if isinstance(value, list):
            return [prune(item) for item in value]
        return value

    return prune(display.qualification_view(report))


def _cohort_summary(cohort, run_id, rows, joined):
    statuses = {}
    for case in rows["cases"]:
        statuses[case["status"]] = statuses.get(case["status"], 0) + 1
    return {
        "cohort": cohort,
        "run_id": run_id,
        "case_count": len(rows["cases"]),
        "status_counts": dict(sorted(statuses.items())),
        "rows_digest": _digest(rows),
        "joined_samples": joined,
    }


def build_cohort_publication(*, report, registry, deliveries):
    """Fold terminal remap deliveries into a public report, additively.

    ``deliveries`` maps each cohort name to ``{"run_id", "receipts", "plans"}``.
    Receipts must be terminal and digest-valid, and the alias->read-pair mapping
    must come from attested plans rather than from the diagnostic rows. A cohort
    is published under one run identity; redelivering the same rows is a no-op.
    The returned artifact is a private preparation: the caller still has to
    authorize any public write.
    """
    if not isinstance(deliveries, dict) or not deliveries:
        raise ValueError("no remap cohort deliveries supplied")
    if set(deliveries) - set(COHORTS):
        raise ValueError("invalid remap cohort delivery")
    for cohort in deliveries:
        value = deliveries[cohort]
        if isinstance(value, dict):
            continue
        if (not isinstance(value, list)
                or not value
                or any(not isinstance(item, dict) for item in value)):
            raise ValueError("invalid remap cohort delivery")

    before_digest = _digest(_decision_view(report))
    psi_before = copy.deepcopy(report.get("psi", {}))

    merged = copy.deepcopy(report)
    summaries = []
    total = 0
    for cohort in COHORTS:
        if cohort not in deliveries:
            continue
        cohort_deliveries = deliveries[cohort]
        if isinstance(cohort_deliveries, dict):
            cohort_deliveries = [cohort_deliveries]
        if (not isinstance(cohort_deliveries, list)
                or any(not isinstance(item, dict) for item in cohort_deliveries)):
            raise ValueError("invalid remap cohort delivery")
        for delivery in cohort_deliveries:
            run_id = delivery.get("run_id")
            rows = runner.build_rows(
                delivery.get("receipts", []), run_id=run_id, cohort=cohort)
            display.validate_rows(rows)
            mapping = ctl.attested_input_mapping(delivery.get("plans", []))
            ctl.require_independent_attested_mapping(mapping, rows)
            merged, joined = display.merge_diagnostic_report(
                merged, registry, rows, attested_inputs=mapping)
            summaries.append(_cohort_summary(cohort, run_id, rows, joined))
            total += len(rows["cases"])

    # The public report may gain diagnostic arms; nothing else may change.
    if _digest(_decision_view(merged)) != before_digest:
        raise ValueError("remap publication changed a decision input")
    if merged.get("psi", {}) != psi_before:
        raise ValueError("remap publication changed PSI")
    display.validate_display_contract(merged)

    return {
        "schema": COHORT_SCHEMA,
        "qualification_claim": "NONE",
        "diagnostic_only": True,
        "executed_here": False,
        "published_here": False,
        "method": runner.TOOL_ID,
        "method_kind": runner.METHOD_KIND,
        "reference_based": True,
        "de_novo": False,
        "report": merged,
        "qualification_view_digest": before_digest,
        "psi_unchanged": True,
        "invariance_proven": True,
        "case_count": total,
        "cohorts": summaries,
    }


def _file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_deliveries(root):
    """Group immutable canonical receipts with their attested plans.

    Only ``<root>/remap/receipts`` and ``<root>/remap/attempts`` are read.
    Nothing here writes to the receipt root, launches MiCall, or changes a
    gate. A receipt without its own controller-attested plan is refused.
    """
    root = Path(root)
    receipts_dir = root / "remap" / "receipts"
    attempts_dir = root / "remap" / "attempts"
    if not receipts_dir.is_dir():
        return {}, {"receipt_files": {}, "plan_files": {}}

    plans = {}
    plan_files = {}
    if attempts_dir.is_dir():
        for path in sorted(attempts_dir.glob("*/plan.json")):
            plan = json.loads(path.read_bytes())
            if plan.get("schema") != runner.PLAN_SCHEMA:
                raise ValueError("remap attempt plan has an unknown schema")
            key = (plan.get("cohort"), plan.get("run_id"), plan.get("alias"))
            if not all(isinstance(item, str) and item for item in key):
                raise ValueError("remap attempt plan lacks a run binding")
            if key in plans:
                raise ValueError("duplicate remap plan for a case identity")
            plans[key] = plan
            plan_files[key[2]] = _file_digest(path)

    groups = {}
    receipt_files = {}
    for path in sorted(receipts_dir.glob("*.json")):
        receipt = json.loads(path.read_bytes())
        if receipt.get("schema") != runner.RECEIPT_SCHEMA:
            raise ValueError("canonical receipt has an unknown schema")
        alias, cohort, run_id = (receipt.get("alias"), receipt.get("cohort"),
                                 receipt.get("run_id"))
        if alias != path.stem:
            raise ValueError("canonical receipt filename disagrees with alias")
        if not all(isinstance(item, str) and item for item in
                   (alias, cohort, run_id)):
            raise ValueError("canonical receipt lacks a run binding")
        key = (cohort, run_id)
        group = groups.setdefault(key, {
            "cohort": cohort, "run_id": run_id,
            "receipts": [], "plans": []})
        if any(item["alias"] == alias for item in group["receipts"]):
            raise ValueError("duplicate canonical receipt for a case")
        plan = plans.get((cohort, run_id, alias))
        if plan is None:
            raise ValueError("canonical receipt lacks its attested plan")
        group["receipts"].append(receipt)
        group["plans"].append(plan)
        receipt_files[alias] = _file_digest(path)

    # Incremental publication may add cases from distinct attempt IDs in the
    # same cohort. Each (cohort, run_id) group stays independently bound and
    # is merged additively; per-case conflicts still fail closed.
    deliveries = {}
    for (cohort, _run_id), value in groups.items():
        deliveries.setdefault(cohort, []).append(value)
    return deliveries, {"receipt_files": receipt_files,
                        "plan_files": plan_files}


def verify_publication_registry(registry):
    """Bind the publication to the exact upstream base and no space gate."""
    display.validate_registry(registry)
    if registry["image"]["sha256"] != runner.IMAGE_ID:
        raise ValueError("remap registry is not bound to the exact upstream base")
    if (registry.get("source_commit") != runner.SOURCE_COMMIT
            or registry.get("frozen_master_commit") != runner.SOURCE_COMMIT):
        raise ValueError("remap registry source pin drift")
    if registry["reference_panel_sha256"] != runner.PANEL_SHA256:
        raise ValueError("remap registry does not pin the frozen scoring panel")
    guard = registry.get("guard") or {}
    if any("free" in key or "reserve" in key or "space" in key
           for key in guard):
        raise ValueError("remap registry reintroduces a space gate")
    intent = registry.get("intent018") or {}
    if (intent.get("minimum_free_bytes") is not None
            or intent.get("space_gate") not in (None, "removed")):
        raise ValueError("remap registry reintroduces an Intent018 space gate")
    contract = registry.get("base_contract")
    if contract is not None:
        if (contract.get("upstream_base_image_sha256") != runner.IMAGE_ID
                or contract.get("upstream_base_oci_digest")
                != runner.IMAGE_DIGEST.removeprefix("sha256:")):
            raise ValueError("remap base contract does not attest the frozen base")
        if runner.IMAGE_ID in (contract.get("forbidden_image_ids") or []):
            raise ValueError("remap base contract permits the retired image")
    return registry


def publish_remap_receipts(*, site, root, registry, validate=True):
    """Additively publish canonical remap receipts into a staged site.

    ``site`` must be a writable staged copy: the caller owns any deployment.
    The canonical receipt root is read-only here. The public report is written
    through a ``.pending`` file and an atomic replace only after the staged
    site passes the normal fail-closed public validation.
    """
    site = Path(site)
    report_path = site / "data" / "runs.json"
    before = report_path.read_bytes()
    report = json.loads(before)
    deliveries, files = load_deliveries(root)
    proof = {
        "schema": PUBLICATION_SCHEMA,
        "status": "noop",
        "cohorts": [],
        "case_count": 0,
        "files": files,
    }
    if not deliveries:
        return proof
    record = (dict(registry) if isinstance(registry, dict)
              else json.loads(Path(registry).read_bytes()))
    verify_publication_registry(record)
    artifact = build_cohort_publication(
        report=report, registry=record, deliveries=deliveries)
    merged = artifact["report"]
    current_publish.monotone(report, merged)
    payload = (json.dumps(merged, sort_keys=True, indent=2) + "\n").encode()

    pending = report_path.with_name(report_path.name + ".pending")
    pending.write_bytes(payload)
    try:
        if validate:
            with tempfile.TemporaryDirectory(
                    prefix="remap-publication-validate-") as td:
                staged = Path(td) / "bench"
                shutil.copytree(site, staged)
                (staged / "data" / "runs.json.pending").replace(
                    staged / "data" / "runs.json")
                site_build.validate_public_site(staged)
        pending.replace(report_path)
    finally:
        if pending.exists():
            pending.unlink()
    proof.update({
        "status": "unchanged" if payload == before else "published",
        "cohorts": artifact["cohorts"],
        "case_count": artifact["case_count"],
        "qualification_view_digest": artifact["qualification_view_digest"],
        "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "registry_sha256": _digest(record),
    })
    if not isinstance(registry, dict):
        proof["registry_file_sha256"] = _file_digest(registry)
    return proof


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, required=True,
                        help="staged site copy; the caller owns deployment")
    parser.add_argument("--root", type=Path, required=True,
                        help="read-only PX root holding remap receipts/plans")
    parser.add_argument("--registry", type=Path, required=True,
                        help="coordinator publication registry")
    parser.add_argument("--no-validate", action="store_true",
                        help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    proof = publish_remap_receipts(
        site=args.site, root=args.root, registry=args.registry,
        validate=not args.no_validate)
    print("REMAP_PUBLICATION_PROOF " + json.dumps(proof, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
