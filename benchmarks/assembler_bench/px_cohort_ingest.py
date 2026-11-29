"""Neutral ingestion of immutable PX cohort case receipts into /bench/.

Only terminal, source-bound receipts are admitted. Genuine scores, diagnostic
metrics, failures and observed peak RAM are merged into the cohort-owned
evidence; original seven measurements are never rewritten. Launcher wall time
is never presented as the in-container runtime metric.
"""
import argparse
import hashlib
import json
import math
import re
import tempfile
import shutil
from pathlib import Path
from datetime import datetime, timezone

from .current_inputs import PANEL, PHYSICAL_MANIFEST
from .current_validation_v2 import V6_COHORT_SHA
from .public_metrics import CATALOG
from . import px_cohort_scheduler as sched
from . import px_timing_semantics as timing
from .public_view import (EVIDENCE_SCHEMA, PHYSICAL_SCORE, SYNTHETIC_SCORE,
                          assert_clean_object, merge_evidence, scrub)
from .px_ram_semantics import (COMPARABLE_KEY, RAW_BYTES_KEY, classify,
                               normalize_case, observed_mib,
                               validate_publication)

CASE_SCHEMA = "ivanka.px.case.receipt.v1"
INDEX_SCHEMA = "ivanka.px.case.receipt-index.v1"
RESULT_SCHEMA = "ivanka.exploratory.per-sample.v1"
RESOURCE_SCHEMA = "ivanka.px.arm-resource.v1"
DIAGNOSTIC_SCHEMA = "ivanka.px.diagnostics.v3"
SCORE_METHOD = "best_final_max_contig_local_alignment_over_reference_panel"
ALIAS = re.compile(r"^PX-([RH])([0-9]{3})$")
SHA64 = re.compile(r"^[0-9a-f]{64}$")


def _load(path):
    return json.loads(Path(path).read_bytes())


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _arm_of(receipt):
    """Recover the canonical arm identity from an indexed receipt."""
    return {key: receipt[key] for key in (
        "tool_id", "cohort", "alias", "input_sha256", "source_commit",
        "adapter_commit", "image_sha256")}


def _read_index(root):
    index = _load(root / "receipts" / "index.json")
    if (index.get("schema") != INDEX_SCHEMA
            or not isinstance(index.get("entries"), dict)
            or not index["entries"]):
        raise ValueError("invalid PX case receipt index")
    for name, digest in index["entries"].items():
        if not SHA64.fullmatch(digest):
            raise ValueError("invalid PX receipt digest")
        path = root / "receipts" / (name + ".json")
        if not path.is_file() or _digest(path) != digest:
            raise ValueError("PX case receipt differs from index: " + name)
    return index


def _physical_alias(receipt, real_data, match):
    """Bind a physical alias to the original read-pair bytes of a cohort case."""
    if match.group(1) != "R":
        raise ValueError("PX physical alias must name a real cohort case")
    alias = match.group(1) + match.group(2)
    from .real_public import sample_aliases
    samples = sample_aliases(Path(real_data))
    sample = next((name for name, public in samples.items()
                   if public == alias), None)
    if sample is None:
        raise ValueError("PX alias is not a canonical cohort case")
    folder = Path(real_data) / "samples" / sample
    inputs = receipt.get("input_sha256", {})
    for mate in ("R1", "R2"):
        path = next(folder.glob("*_" + mate + "_001.fastq.gz"), None)
        if (path is None or not SHA64.fullmatch(inputs.get(mate, ""))
                or _digest(path) != inputs[mate]):
            raise ValueError("PX input hash differs from original source pair")
    return ("real", alias)


def _synthetic_alias(receipt, match):
    """Bind a synthetic alias to the frozen v6 read and truth hashes.

    The hash-pinned 464-case cohort is the only authority for which source
    case a public alias names and for its read/truth digests. The truth digest
    is never published or supplied to an assembler; the pinned posthoc scorer
    verifies it before emitting a score, and its source identity is checked
    against the result file during ingestion.
    """
    if match.group(1) != "H":
        raise ValueError("PX synthetic alias must name a synthetic cohort case")
    manifest = Path(sched.SYNTHETIC_COHORT)
    if sched.sha256_file(manifest) != sched.SYNTHETIC_COHORT_SHA256:
        raise ValueError("frozen synthetic cohort manifest changed")
    cases = json.loads(manifest.read_bytes())["cases"]
    if (len(cases) != sched.SYNTHETIC_COUNT
            or len({case["id"] for case in cases}) != sched.SYNTHETIC_COUNT):
        raise ValueError("frozen synthetic cohort is not the 464-case cohort")
    aliases = sched.canonical_aliases((case["id"] for case in cases),
                                      "synthetic")
    source_id = next((item for item, alias in aliases.items()
                      if alias == receipt.get("alias")), None)
    if source_id is None:
        raise ValueError("PX alias is not a canonical synthetic cohort case")
    digests = next(case["sha256"] for case in cases
                   if case["id"] == source_id)
    expected = {mate: digests["reads/" + mate + ".fastq.gz"]
                for mate in ("R1", "R2")}
    truth = digests.get("hidden-truth/haplotypes.fasta")
    if not SHA64.fullmatch(truth or ""):
        raise ValueError("frozen synthetic cohort lacks a truth hash")
    inputs = receipt.get("input_sha256")
    if (not isinstance(inputs, dict) or set(inputs) != set(expected)
            or any(not SHA64.fullmatch(inputs.get(mate, ""))
                   or inputs[mate] != expected[mate] for mate in expected)):
        raise ValueError("PX input hash differs from frozen synthetic cohort")
    return truth


def _canonical_alias(receipt, real_data):
    """Bind a public alias to the original read-pair bytes of a cohort case."""
    match = ALIAS.fullmatch(receipt.get("alias", ""))
    if not match:
        return None
    cohort = receipt.get("cohort")
    if cohort == "physical":
        return _physical_alias(receipt, real_data, match)
    if cohort == "synthetic":
        _synthetic_alias(receipt, match)
        return ("synthetic", match.group(1) + match.group(2))
    return None


def _cohort_fields(cohort):
    """Return the manifest, score unit, method and panel of a public cohort."""
    if cohort == "real":
        return PHYSICAL_MANIFEST, PHYSICAL_SCORE, SCORE_METHOD, PANEL
    if cohort == "synthetic":
        return V6_COHORT_SHA, SYNTHETIC_SCORE, SYNTHETIC_SCORE, None
    raise ValueError("unknown PX publication cohort")


def _metrics(diagnostics):
    values = scrub(diagnostics.get("metrics", {}).get(
        "canonical_micall", {}).get("values", {}))
    result = {}
    for key, value in values.items():
        name = "nuc_soft_clips_count" if key == "soft_clips_count" else key
        if name in CATALOG and type(value) in (int, float) and math.isfinite(
                value) and value >= 0:
            result[name] = value
    return result


def _failed_case(root, name, receipt, provenance, cohort, alias):
    """Publish an accepted terminal failure without fabricating measurements."""
    arm = {key: receipt[key] for key in (
        "tool_id", "cohort", "alias", "source_commit", "adapter_commit",
        "image_sha256", "input_sha256")}
    if sched.receipt_id(arm) != name:
        raise ValueError("PX failure receipt name differs from identity")
    verified = sched.verify_receipt(root, arm)
    if verified != receipt:
        raise ValueError("PX failure receipt is not verified")
    if (receipt["failure_reason"] in sched.INFRASTRUCTURE_FAILURE_REASONS
            and receipt.get("attempt", 1) < sched.MAX_INFRA_ATTEMPTS):
        return None  # pending retry, not a completed failed measurement
    resource_path = root / "results" / (name + "-resource.json")
    if not resource_path.is_file():
        return None
    resource = _load(resource_path)
    raw = receipt.get(RAW_BYTES_KEY)
    if (resource.get("schema") != RESOURCE_SCHEMA
            or resource.get("tool_id") != receipt["tool_id"]
            or resource.get("alias") != receipt["alias"]
            or resource.get("cohort") != receipt["cohort"]
            or resource.get("outcome") != "failure"
            or resource.get("attempt", 1) != receipt.get("attempt", 1)
            or resource.get(RAW_BYTES_KEY) != raw):
        raise ValueError("PX failure resource evidence differs from receipt")
    if raw is not None and observed_mib(raw) is None:
        raise ValueError("PX failure has invalid RAM observation")
    fields, diagnostics = classify(raw, receipt)
    manifest, origin, method, panel = _cohort_fields(cohort)
    fields.update({
        "cohort": cohort, "canonical_alias": alias,
        "outcome": "failure", "failure_reason": receipt["failure_reason"],
        "score": None, "canonical_manifest_sha256": manifest,
        "score_origin": origin,
        "reference_panel_sha256": panel, "method": method,
        "launcher_seconds": None, timing.RUNTIME_KEY: None,
        "input_sha256": receipt["input_sha256"],
        "output_sha256": None, "diagnostics": diagnostics,
        "source_commit": provenance.get("source_commit"),
        "adapter_commit": provenance.get("adapter_commit"),
        "image_sha256": provenance.get("image_sha256"),
        "attempt": receipt.get("attempt", 1),
        "binding_receipts": 3,
    })
    return fields


def _case(root, name, receipt, assembler, real_data):
    """Validate one receipt and its post-hoc result/resource/diagnostic files."""
    tool = receipt.get("tool_id")
    if tool != assembler["id"]:
        raise ValueError("PX case receipt tool mismatch")
    provenance = assembler.get("provenance", assembler)
    for key in ("source_commit", "adapter_commit", "image_sha256"):
        if receipt.get(key) != provenance.get(key):
            raise ValueError("PX case provenance differs from registry")
    if receipt.get("schema") != CASE_SCHEMA or receipt.get("terminal") is not True:
        raise ValueError("PX case is not a terminal receipt")
    if timing.has_proof_keys(receipt) and not timing.attested(receipt):
        raise ValueError("PX timing proof is incomplete or unpinned")
    bound = _canonical_alias(receipt, real_data)
    if bound is None:
        return None
    cohort, alias = bound
    manifest, origin, method, panel = _cohort_fields(cohort)
    if receipt.get("outcome") == "failure":
        return _failed_case(root, name, receipt, provenance, cohort, alias)
    if receipt.get("outcome") != "success":
        raise ValueError("unknown PX terminal outcome")
    stem = name
    files = (root / "results" / (stem + "-results.json"),
             root / "results" / (stem + "-resource.json"),
             root / "diagnostics" / (stem + ".json"))
    if not all(path.is_file() for path in files):
        return None  # no receipt-bound post-hoc evidence to publish
    result, resource, diagnostics = (_load(path) for path in files)
    if (result.get("schema") != RESULT_SCHEMA
            or result.get("tool_id") != tool
            or result.get("cohort") != receipt["cohort"]
            or resource.get("schema") != RESOURCE_SCHEMA
            or resource.get("tool_id") != tool
            or diagnostics.get("schema") != DIAGNOSTIC_SCHEMA
            or diagnostics.get("tool_id") != tool):
        raise ValueError("PX post-hoc files do not match terminal receipt")
    if (diagnostics.get("output_sha256") != receipt.get("output_sha256")
            or diagnostics.get("runner_receipt_sha256") != receipt[
                "runner_receipt_sha256"]):
        raise ValueError("PX diagnostic evidence is not receipt-bound")
    samples = result.get("samples")
    if not isinstance(samples, list) or len(samples) != 1:
        raise ValueError("PX result must carry exactly one receipt-bound sample")
    row = samples[0]
    if row.get("method") != method and cohort == "synthetic":
        raise ValueError(
            "PX synthetic score method is incompatible with the public "
            "synthetic metric; correct the prospective posthoc to emit " +
            SYNTHETIC_SCORE)
    if (row.get("alias") != receipt["alias"] or row.get("outcome") != receipt["outcome"]
            or row.get("method") != method):
        raise ValueError("PX score method or alias mismatched")
    if panel is not None:
        if row.get("reference_panel_sha256") != panel:
            raise ValueError("PX physical score differs from the reference panel")
    elif row.get("reference_panel_sha256") is not None:
        raise ValueError("PX synthetic score must not carry a physical reference panel")
    if cohort == "synthetic":
        from . import px_posthoc
        for key in ("source_commit", "adapter_commit", "image_sha256"):
            if result.get(key) != receipt.get(key):
                raise ValueError("PX result provenance differs from receipt")
        for key in ("output_sha256", "runner_receipt_sha256"):
            if row.get(key) != receipt.get(key):
                raise ValueError("PX result " + key + " differs from receipt")
        # The frozen truth digest is opened only by the pinned scorer. Bind
        # that exact source identity before admitting a synthetic score.
        if result.get("scorer_source_sha256") != px_posthoc.source_sha256():
            raise ValueError(
                "PX synthetic scorer does not verify the frozen truth hash")
        truth_claim = row.get("truth_sha256") or result.get("truth_sha256")
        truth = _synthetic_alias(receipt, ALIAS.fullmatch(receipt["alias"]))
        if not SHA64.fullmatch(truth_claim or "") or truth_claim != truth:
            raise ValueError(
                "PX synthetic truth hash differs from the frozen cohort")
        if result.get("expected_sample_count") != sched.SYNTHETIC_COUNT:
            raise ValueError(
                "PX synthetic result is not bound to the frozen 464-case cohort")
    failure = receipt.get("failure_reason")
    if receipt["outcome"] == "success":
        score = row.get("score")
        if type(score) not in (int, float) or not math.isfinite(score) or score < 0:
            raise ValueError("PX success has no genuine score")
    else:
        score = None
    raw = receipt.get(RAW_BYTES_KEY)
    if (raw is not None and (isinstance(raw, bool)
            or not isinstance(raw, (int, float)) or not math.isfinite(raw)
            or raw < 0) or resource.get(RAW_BYTES_KEY) != raw):
        raise ValueError("PX observed peak RAM is not reconciled")
    # Only the index-bound receipt can attest comparable scope. Resource and
    # result side files are post-hoc and never promote a legacy reading.
    fields, ram_diagnostics = classify(raw, receipt)
    for record in (resource, row):
        if (record.get(COMPARABLE_KEY) is not None
                and record[COMPARABLE_KEY] != observed_mib(raw)):
            raise ValueError("attested peak RAM differs from the raw receipt")
    coverage = diagnostics["metrics"].get("exact_coverage", {})
    metrics = _metrics(diagnostics)
    metrics.update(ram_diagnostics)
    # A comparable runtime exists only when the index-bound receipt carries
    # the complete, pinned timer proof. Legacy seconds stay unlabeled and are
    # never published as a measured runtime.
    proof = timing.timing_fields(receipt)
    runtime = timing.comparable_seconds(receipt) if proof else None
    if proof and runtime is None:
        raise ValueError("attested PX receipt has no valid runtime")
    fields.update({
        "cohort": cohort, "canonical_alias": alias,
        "outcome": receipt["outcome"],
        "canonical_manifest_sha256": manifest,
        "failure_reason": failure, "score": score,
        "score_origin": origin,
        "reference_panel_sha256": panel, "method": method,
        "scorer_source_sha256": result.get("scorer_source_sha256"),
        timing.LAUNCHER_KEY: None if proof else receipt.get("seconds"),
        timing.RUNTIME_KEY: runtime,
        timing.ORIGIN_KEY: proof[timing.ORIGIN_KEY] if proof
        else timing.LEGACY_ORIGIN,
        "input_sha256": receipt["input_sha256"],
        "output_sha256": receipt["output_sha256"],
        "source_commit": provenance.get("source_commit"),
        "adapter_commit": provenance.get("adapter_commit"),
        "image_sha256": provenance.get("image_sha256"),
        "diagnostics": metrics,
        "exact_coverage": {
            "status": coverage.get("status", "unavailable"),
            "unavailable_reason": coverage.get("unavailable_reason"),
        },
        "binding_receipts": 5,
    })
    if proof:
        fields.update(proof)
    # A success beyond the fixed two-attempt budget is admitted only when its
    # one-shot authorization was consumed before dispatch. Public evidence
    # carries that digest so supersession can be re-checked without live state.
    fields["attempt"] = receipt.get("attempt", 1)
    if fields["attempt"] > sched.MAX_INFRA_ATTEMPTS:
        from . import px_retry_authorization as authz
        record = authz.verify_spent(root, _arm_of(receipt))
        if record is None:
            raise ValueError("PX retry success has no consumed authorization")
        fields["retry_authorization_sha256"] = record["authorization_sha256"]
    return fields


def _authorized_supersession(root, receipt, existing, case):
    """Allow only a hash-authorized retry to replace an infrastructure failure.

    Historical failures remain in evidence as ``superseded`` rows with every
    original metric. Genuine scientific failures, terminal successes and
    un-authorized extra attempts are never replaced.
    """
    if not (existing.get("outcome") == "failure"
            and existing.get("failure_reason")
            in sched.INFRASTRUCTURE_FAILURE_REASONS
            and case.get("outcome") == "success"
            and case.get("attempt") == sched.AUTHORIZED_EXTRA_ATTEMPT):
        return False
    from . import px_retry_authorization as authz
    record = authz.verify_spent(root, _arm_of(receipt))
    if (record is None
            or case.get("retry_authorization_sha256")
            != record["authorization_sha256"]):
        return False
    # Original metrics belong to the same canonical arm; never repoint them.
    for key in ("source_commit", "adapter_commit", "image_sha256",
                "input_sha256"):
        if existing.get(key) is not None and existing.get(key) != case.get(key):
            return False
    return True


def reconcile_case(cases, case, root, receipt):
    """Append a case, or narrowly supersede a preserved infrastructure failure.

    Return True only when evidence actually changed. The superseded row is kept
    verbatim so its failure reason, RAM observation and diagnostics survive.
    """
    for index, existing in enumerate(cases):
        if (existing.get("cohort") != case["cohort"]
                or existing.get("canonical_alias") != case["canonical_alias"]):
            continue
        if not _authorized_supersession(root, receipt, existing, case):
            return False
        superseding = dict(case)
        superseding["superseded"] = [json.loads(json.dumps(existing))]
        cases[index] = superseding
        return True
    cases.append(case)
    return True


def assert_no_stale_scores(report, evidence, incoming=None):
    """Never replace provenance under a score that disagrees with a receipt.

    Aliases repeat across tools and cohorts, so the guard is keyed by tool and
    cohort as well as alias. Incoming receipts are checked before any
    provenance is adopted, not only the already published evidence rows.
    """
    published = {}
    for run in report.get("runs", []):
        cohort = run.get("cohort")
        for sample in run.get("samples", []):
            alias = sample["alias"]
            source = cohort
            if cohort == "combined":
                source = ("real" if alias.startswith("R-") else
                          "synthetic" if alias.startswith("S-") else None)
            alias = alias.split("-", 1)[-1]
            sources = [source] if source else ["real", "synthetic"]
            for tool, score in sample.get("score", {}).items():
                if score is not None:
                    for name in sources:
                        published[(tool, name, alias)] = score
    items = list(evidence.get("assemblers", [])) + list(incoming or [])
    for item in items:
        for case in item.get("cases", []):
            alias = case.get("canonical_alias")
            cohort = case.get("cohort")
            keys = [(item["id"], cohort, alias)] if cohort else [
                (item["id"], name, alias) for name in ("real", "synthetic")]
            for key in keys:
                if (key in published and case.get("score") is not None
                        and published[key] != case["score"]):
                    raise ValueError("preexisting sample score disagrees with evidence")


def refresh_registry_provenance(evidence, registry_path, handoff_dir):
    """Adopt every verified supervisor handoff in a registry activation.

    All activated tools are treated equally: a handoff is accepted only when
    its image/pilot receipt digests, adapter pin and image identity match the
    active registry entry and its source-bound receipts. Scored cases without
    case-level pins inherit the assembler's published binding.
    """
    from . import exploratory_policy
    from .adapter_branch_refs import adapter_provenance
    registry = _load(registry_path)
    if registry.get("schema") != "ivanka.exploratory.assemblers.v1":
        raise ValueError("unsupported PX registry activation schema")
    branches = registry.get("adapter_branch_commits", {})
    candidates = {item["id"]: item for item in registry["candidates"]}
    assemblers = {item["id"]: item for item in evidence["assemblers"]}
    adopted = []
    for path in sorted(Path(handoff_dir).glob("*.json")):
        handoff = _load(path)
        if handoff.get("schema") != "ivanka.px.supervisor.handoff.v1":
            continue
        tool = handoff.get("tool_id")
        item = candidates.get(tool)
        target = assemblers.get(tool)
        if item is None or target is None:
            continue
        # Provenance publication is cohort admission, not just receipt
        # validity. A pinned but non-cohort-admitted candidate is refused
        # even when its handoff, receipts and adapter chain verify.
        try:
            admitted = exploratory_policy.cohort_eligible(registry, tool)
        except (KeyError, TypeError, StopIteration):
            admitted = False
        if not admitted:
            continue
        adapter = branches.get(tool)
        image_evidence = item.get("image_evidence") or {}
        pilot_evidence = item.get("pilot_evidence") or {}
        # An activated handoff without pilot evidence is not publishable; the
        # generic reader skips it instead of inventing provenance or crashing.
        if (not image_evidence.get("path") or not pilot_evidence.get("path")
                or not Path(image_evidence["path"]).is_file()
                or not Path(pilot_evidence["path"]).is_file()):
            continue
        pilot = _load(pilot_evidence["path"])
        # Handoff digests must be the digests carried by the registry itself.
        if (not all(SHA64.fullmatch(handoff.get(key, "")) for key in (
                "image_receipt_sha256", "pilot_receipt_sha256"))
                or image_evidence.get("sha256") != handoff["image_receipt_sha256"]
                or pilot_evidence.get("sha256") != handoff["pilot_receipt_sha256"]
                or _digest(image_evidence["path"]) != handoff[
                    "image_receipt_sha256"]
                or _digest(pilot_evidence["path"]) != handoff[
                    "pilot_receipt_sha256"]):
            raise ValueError("handoff receipt digests do not bind registry evidence")
        if (not adapter or adapter != pilot.get("adapter_commit")
                or item.get("image_sha256") != handoff.get("image_sha256")
                or item.get("image_sha256") != pilot.get("image_sha256")
                or pilot.get("source_commit") != item.get("source_commit")):
            raise ValueError("handoff adapter/image/source pins disagree")
        # The registry's exact adapter pin is authoritative. Every activated
        # tool is treated alike: no hardcoded per-tool exception, and no
        # provenance unless that exact commit has an independently observed
        # fork branch.
        try:
            neutral_pins = adapter_provenance(tool, adapter)
        except ValueError:
            continue
        item = dict(item, adapter_commit=adapter)
        if (not exploratory_policy.verified_receipt(
                item, image_evidence, "image")
                or not exploratory_policy.verified_receipt(
                    item, pilot_evidence, "pilot")):
            raise ValueError("activated tool lacks source-bound receipts")
        outcomes = {}
        for cohort in ("physical", "synthetic"):
            arm = pilot.get(cohort)
            outcomes[cohort] = arm.get("status") if isinstance(arm, dict) else None
        # Publication follows terminal-outcome policy, not qualification: a
        # verified policy-admitted pair with one physical success and one
        # honest synthetic failure is genuine measured evidence and its actual
        # outcomes are published verbatim. Partial, malformed or non-terminal
        # pilots are refused; no score, proxy zero or admission is invented.
        if any(status not in sched.TERMINAL_OUTCOMES
               for status in outcomes.values()):
            continue
        for case in target.get("cases", []):
            if case.get("score") is None:
                continue
            # Cases measured before case-level pinning inherit the assembler's
            # published binding. A handoff must never repoint a published
            # score to a different adapter or image.
            bound_adapter = (case.get("adapter_commit")
                             or target.get("adapter_commit"))
            bound_image = case.get("image_sha256") or target.get("image_sha256")
            if ((bound_adapter and bound_adapter != adapter)
                    or (bound_image
                        and bound_image != handoff["image_sha256"])):
                raise ValueError("handoff would rewrite measured case provenance")
        profile = dict(target)
        profile["adapter_commit"] = adapter
        profile["image_sha256"] = item["image_sha256"]
        profile.update(neutral_pins)
        profile["pilot"] = {
            "image_receipt_sha256": handoff["image_receipt_sha256"],
            "pilot_receipt_sha256": handoff["pilot_receipt_sha256"],
            "outcomes": outcomes,
        }
        if profile == target:
            continue  # already published: no artificial addition
        target.clear()
        target.update(profile)
        adopted.append(tool)
    return adopted


def ingest(report, evidence, root, real_data, registry_path=None,
           handoff_dir=None):
    """Return updated evidence and report with genuine cohort receipts joined."""
    if evidence.get("schema") != EVIDENCE_SCHEMA:
        raise ValueError("unsupported assembler evidence schema")
    root = Path(root)
    index = _read_index(root)
    receipts = {name: _load(root / "receipts" / (name + ".json"))
                for name in sorted(index["entries"])}
    result = scrub(json.loads(json.dumps(evidence)))
    added = []
    # Scheduler-produced remap receipts are admitted automatically through
    # their own authenticated namespace; no manual data-only update is needed
    # to make a new terminal diagnostic case visible in /bench/.
    from . import remap_production_ingest as remap_ingest
    result, remap_changes = remap_ingest.ingest_remap_receipts(
        root=root, evidence=result, real_data=real_data)
    added.extend(("micall-remap", "ingest", change)
                 for change in remap_changes)
    assemblers = {item["id"]: item for item in result["assemblers"]}
    if registry_path and handoff_dir:
        incoming = []
        for name, receipt in receipts.items():
            if receipt.get("tool_id") not in assemblers:
                continue
            result_path = root / "results" / (name + "-results.json")
            if not result_path.is_file():
                continue
            row = _load(result_path).get("samples", [{}])[0]
            incoming.append({"id": receipt["tool_id"], "cases": [{
                "cohort": "real" if receipt.get("cohort") == "physical"
                else receipt.get("cohort"),
                "canonical_alias": (receipt.get("alias") or "").replace(
                    "PX-", "", 1), "score": row.get("score")}]})
        assert_no_stale_scores(report, evidence, incoming)
        for tool in refresh_registry_provenance(
                result, registry_path, handoff_dir):
            added.append(("registry", tool, "activation"))
    # Re-scope older evidence rows whose launcher-group reading was published
    # as a comparable peak. Only a hash-bound receipt may re-attest a case;
    # raw receipts are never rewritten.
    bound_receipts = {}
    for receipt in receipts.values():
        tool = receipt.get("tool_id")
        if tool not in assemblers:
            continue
        bound = _canonical_alias(receipt, real_data)
        if bound is not None:
            cohort, alias = bound
            bound_receipts[(tool, cohort, alias)] = receipt
    for item in assemblers.values():
        # Reference-based remap is measured through its separately verified
        # receipt namespace. Ordinary PX index entries cannot attest or
        # invalidate its in-container clock and whole-container RSS.
        if item["id"] == "micall-remap":
            continue
        for case in item.get("cases", []):
            key = (item["id"], case.get("cohort"), case.get("canonical_alias"))
            normalize_case(case, bound_receipts.get(key))
            timing.normalize_case(case, bound_receipts.get(key))
    for name, receipt in receipts.items():
        tool = receipt.get("tool_id")
        if tool not in assemblers:
            continue
        case = _case(root, name, receipt, assemblers[tool], real_data)
        if case is None:
            continue
        cases = assemblers[tool].setdefault("cases", [])
        if not reconcile_case(cases, case, root, receipt):
            continue
        added.append((tool, case["cohort"], case["canonical_alias"]))
    assert_clean_object(result)
    merged, joined = merge_evidence(report, result)
    return result, merged, added, joined


def publish(site, root, real_data, registry_path=None, handoff_dir=None):
    """Atomically update evidence and runs.json after full-site validation."""
    from .site_build import validate_public_site
    site = Path(site)
    evidence = _load(site / "data/assembler-evidence.json")
    report = _load(site / "data/runs.json")
    updated, merged, added, joined = ingest(
        report, evidence, root, real_data, registry_path, handoff_dir)
    validate_publication(merged, updated)
    if merged != report or updated != evidence:
        merged["published_at"] = datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory(prefix="px-ingest-") as scratch:
        staged = Path(scratch) / "bench"
        shutil.copytree(site, staged)
        # The catalog may have gained a scoped RAM diagnostic in the source
        # while the site still carries the previous generated snapshot.
        from .current_runs import blank_mapping
        mapping_path = staged / "data/mapping-diagnostics.json"
        mapping_path.write_text(
            json.dumps(blank_mapping(merged["runs"][0]),
                       sort_keys=True, indent=2) + "\n")
        (staged / "data/assembler-evidence.json").write_text(
            json.dumps(updated, sort_keys=True,
                       separators=(",", ":")) + "\n")
        (staged / "data/runs.json").write_text(
            json.dumps(merged, sort_keys=True, separators=(",", ":")) + "\n")
        validate_public_site(staged)
        for name in ("assembler-evidence.json", "runs.json"):
            pending = site / "data" / (name + ".pending")
            pending.write_bytes((staged / "data" / name).read_bytes())
            pending.replace(site / "data" / name)
    return updated, merged, added


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--real-data", type=Path, required=True)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--handoff-dir", type=Path)
    args = parser.parse_args()
    _, _, added = publish(args.site, args.root, args.real_data,
                          args.registry, args.handoff_dir)
    print("PX_COHORT_INGESTED", len(added), added)


if __name__ == "__main__":
    main()
