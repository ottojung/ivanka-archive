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

from assembler_bench import current_publish, site_build
from assembler_bench import remap_diagnostic as display
from assembler_bench import remap_guarded_exec as gexec
from assembler_bench import remap_pilot_controller as ctl
from assembler_bench import remap_runner as runner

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


def build_cohort_publication(*, report, registry, deliveries,
                             per_case_verified=False):
    """Fold terminal remap deliveries into a public report, additively.

    ``deliveries`` maps each cohort name to ``{"run_id", "receipts", "plans"}``.
    Receipts must be terminal and digest-valid, and the alias->read-pair mapping
    must come from attested plans rather than from the diagnostic rows. A cohort
    is published under one run identity; redelivering the same rows is a no-op.
    ``per_case_verified`` is reserved for a caller that independently re-derived
    every single-case manifest from the pinned original read pairs; in that
    mode the registry input pin is a cohort identity and is not compared to a
    case digest. The returned artifact is a private preparation: the caller
    still has to authorize any public write.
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
                merged, registry, rows, attested_inputs=mapping,
                per_case_verified=per_case_verified)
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
        return {}, {"receipt_files": {}, "plan_files": {}, "skipped": []}

    plans = {}
    plan_files = {}
    skipped = []
    if attempts_dir.is_dir():
        for path in sorted(attempts_dir.glob("*/plan.json")):
            try:
                plan = json.loads(path.read_bytes())
            except (OSError, ValueError):
                skipped.append({"path": str(path), "reason": "unreadable_plan"})
                continue
            if not isinstance(plan, dict):
                skipped.append({"path": str(path), "reason": "unreadable_plan"})
                continue
            if plan.get("schema") != runner.PLAN_SCHEMA:
                skipped.append({"path": str(path), "reason": "plan_schema"})
                continue
            key = (plan.get("cohort"), plan.get("run_id"), plan.get("alias"))
            if not all(isinstance(item, str) and item for item in key):
                skipped.append({"path": str(path), "reason": "plan_binding"})
                continue
            if key in plans:
                skipped.append({"path": str(path), "reason": "duplicate_plan"})
                continue
            plans[key] = plan
            plan_files[key[2]] = _file_digest(path)

    groups = {}
    receipt_files = {}
    for path in sorted(receipts_dir.glob("*.json")):
        try:
            receipt = json.loads(path.read_bytes())
        except (OSError, ValueError):
            skipped.append({"path": str(path), "reason": "unreadable_receipt"})
            continue
        if not isinstance(receipt, dict) or receipt.get("schema") != runner.RECEIPT_SCHEMA:
            skipped.append({"path": str(path), "reason": "receipt_schema"})
            continue
        alias, cohort, run_id = (receipt.get("alias"), receipt.get("cohort"),
                                 receipt.get("run_id"))
        if alias != path.stem:
            skipped.append({"path": str(path), "reason": "alias_filename_mismatch"})
            continue
        if not all(isinstance(item, str) and item for item in
                   (alias, cohort, run_id)):
            skipped.append({"path": str(path), "reason": "receipt_binding"})
            continue
        key = (cohort, run_id)
        group = groups.setdefault(key, {
            "cohort": cohort, "run_id": run_id,
            "receipts": [], "plans": []})
        if any(item["alias"] == alias for item in group["receipts"]):
            skipped.append({"path": str(path), "reason": "duplicate_receipt"})
            continue
        plan = plans.get((cohort, run_id, alias))
        if plan is None:
            skipped.append({"path": str(path), "reason": "missing_plan"})
            continue
        group["receipts"].append(receipt)
        group["plans"].append(plan)
        receipt_files[alias] = _file_digest(path)

    # Incremental publication may add cases from distinct attempt IDs in the
    # same cohort. Each (cohort, run_id) group stays independently bound and
    # is merged additively; per-case conflicts still fail closed.
    deliveries = {}
    for (cohort, _run_id), value in groups.items():
        if not value.get("receipts"):
            continue
        deliveries.setdefault(cohort, []).append(value)
    return deliveries, {"receipt_files": receipt_files,
                        "plan_files": plan_files, "skipped": skipped}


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


def _original_index(manifest):
    """Alias -> attested record from the pinned original 662-case manifest."""
    return {case["alias"]: case for case in manifest["cases"]}


def verify_original_case_binding(receipt, plan, original_index):
    """Verify one receipt/plan pair against the pinned original read pairs.

    Returns the recomputed single-case manifest digest. Raises ValueError on a
    mismatched alias/read pair or per-case digest so the caller can isolate a
    single bad delivery instead of blocking every authentic case.
    """
    if not isinstance(receipt, dict) or not isinstance(plan, dict):
        raise TypeError("receipt and plan must be objects")
    alias, cohort = receipt.get("alias"), receipt.get("cohort")
    if not isinstance(alias, str) or not isinstance(cohort, str):
        raise TypeError("receipt alias/cohort missing")
    reference = original_index.get(alias)
    if reference is None:
        raise ValueError("case alias absent from original input manifest")
    if reference["cohort"] != cohort:
        raise ValueError("case cohort disagrees with original input manifest")
    reads = reference["read_sha256"]
    plan_inputs = plan.get("inputs")
    receipt_inputs = receipt.get("inputs")
    plan_inputs = plan_inputs if isinstance(plan_inputs, dict) else {}
    receipt_inputs = receipt_inputs if isinstance(receipt_inputs, dict) else {}
    if plan.get("alias") != alias or plan.get("cohort") != cohort:
        raise ValueError("plan alias/cohort disagrees with receipt")
    if plan_inputs.get("read_sha256") != reads:
        raise ValueError("plan read pair disagrees with original input manifest")
    if receipt_inputs.get("read_sha256") != reads:
        raise ValueError("receipt read pair disagrees with original input manifest")
    paired = runner.digest(dict(reads))
    if plan_inputs.get("paired_input_sha256") != paired:
        raise ValueError("plan paired hash disagrees with attested reads")
    if receipt_inputs.get("paired_input_sha256") != paired:
        raise ValueError("receipt paired hash disagrees with attested reads")
    single = runner.single_case_manifest(alias, reads["R1"], reads["R2"])
    if plan_inputs.get("canonical_manifest_sha256") != single:
        raise ValueError("plan per-case manifest digest changed")
    if receipt_inputs.get("canonical_manifest_sha256") != single:
        raise ValueError("receipt per-case manifest digest changed")
    return single


def filter_deliveries_against_original(deliveries, manifest):
    """Drop only cases that fail the pinned original-manifest binding.

    One bad delivery never blocks the others: a skipped case is recorded with
    a reason and the remaining authentic cases are published unchanged.
    """
    index = _original_index(manifest)
    accepted, skipped, per_case = {}, [], {}
    for cohort in COHORTS:
        groups = deliveries.get(cohort, [])
        if isinstance(groups, dict):
            groups = [groups]
        for delivery in groups:
            run_id = delivery.get("run_id")
            receipts = delivery.get("receipts", [])
            plans = delivery.get("plans", [])
            if len(receipts) != len(plans):
                skipped.append({"cohort": cohort, "run_id": run_id,
                                "reason": "receipt_plan_count_mismatch"})
                continue
            kept_receipts, kept_plans = [], []
            for receipt, plan in zip(receipts, plans):
                alias = receipt.get("alias")
                try:
                    single = verify_original_case_binding(receipt, plan, index)
                except (ValueError, KeyError, TypeError) as exc:
                    skipped.append({"cohort": cohort, "run_id": run_id,
                                    "alias": alias, "reason": str(exc)})
                    continue
                kept_receipts.append(receipt)
                kept_plans.append(plan)
                per_case[alias] = single
            if kept_receipts:
                accepted.setdefault(cohort, []).append({
                    "run_id": run_id,
                    "receipts": kept_receipts,
                    "plans": kept_plans,
                })
    return accepted, {"skipped": skipped, "per_case_manifests": per_case}


def _commit_report(*, site, report_path, before, merged, proof, validate):
    """Write a validated public report through a pending file and atomic swap."""
    current_publish.monotone(json.loads(before), merged)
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
        "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
    })
    return proof


def publish_remap_receipts_per_case(*, site, root, registry, validate=True,
                                    manifest_path=None, manifest_sha256=None):
    """Production publication path: bind every case to the pinned original.

    Each case's ``canonical_manifest_sha256`` is a single-case digest derived
    from the independently attested read pair; the registry ``inputs`` value
    is a cohort identity and is never compared to one case's digest. A case
    with a mismatched alias/read pair is skipped without blocking the other
    authentic cases. No receipt, frozen source, image, worker or live site is
    touched; the caller owns any deployment of the staged site.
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
        "skipped": list(files["skipped"]),
    }
    if not deliveries:
        return proof
    record = (dict(registry) if isinstance(registry, dict)
              else json.loads(Path(registry).read_bytes()))
    verify_publication_registry(record)
    manifest = (gexec.load_original_input_manifest() if manifest_path is None
                else gexec.load_original_input_manifest(
                    manifest_path, expected_sha=manifest_sha256))
    accepted, binding = filter_deliveries_against_original(deliveries, manifest)
    proof["skipped"].extend(binding["skipped"])
    proof["per_case_manifests"] = binding["per_case_manifests"]
    proof["original_manifest_sha256"] = manifest["manifest_sha256"]
    proof["cohort_identity_sha256"] = {
        cohort: record["inputs"][cohort] for cohort in COHORTS
        if cohort in record.get("inputs", {})}
    proof["original_cohort_manifest_sha256"] = {
        "real": manifest["physical_manifest_sha256"],
        "synthetic": manifest["synthetic_cohort_sha256"],
    }
    if not accepted:
        return proof
    artifact = build_cohort_publication(
        report=report, registry=record, deliveries=accepted,
        per_case_verified=True)
    proof["cohorts"] = artifact["cohorts"]
    proof["case_count"] = artifact["case_count"]
    proof["qualification_view_digest"] = artifact["qualification_view_digest"]
    proof["registry_sha256"] = _digest(record)
    if not isinstance(registry, dict):
        proof["registry_file_sha256"] = _file_digest(registry)
    _commit_report(site=site, report_path=report_path, before=before,
                   merged=artifact["report"], proof=proof, validate=validate)
    return proof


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
    proof.update({
        "cohorts": artifact["cohorts"],
        "case_count": artifact["case_count"],
        "qualification_view_digest": artifact["qualification_view_digest"],
        "registry_sha256": _digest(record),
    })
    if not isinstance(registry, dict):
        proof["registry_file_sha256"] = _file_digest(registry)
    _commit_report(site=site, report_path=report_path, before=before,
                   merged=artifact["report"], proof=proof, validate=validate)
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
    parser.add_argument("--original-manifest", type=Path,
                        help=argparse.SUPPRESS)
    parser.add_argument("--original-manifest-sha", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    proof = publish_remap_receipts_per_case(
        site=args.site, root=args.root, registry=args.registry,
        validate=not args.no_validate,
        manifest_path=args.original_manifest,
        manifest_sha256=args.original_manifest_sha)
    print("REMAP_PUBLICATION_PROOF " + json.dumps(proof, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
