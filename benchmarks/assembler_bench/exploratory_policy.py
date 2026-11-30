"""Fail-closed registry for NONQUALIFYING additional benchmark assemblers."""
import hashlib
import json
import re
from pathlib import Path

ORIGINAL = frozenset(("ivanka", "iva", "haploflow", "megahit", "abyss", "spades", "velvet"))
EXPERIMENTAL = frozenset(("skesa", "idba-ud", "minia", "ray", "unicycler",
                          "tadpole", "soapdenovo2", "fermi-lite", "penguin", "savage-denovo"))
SHA40 = re.compile(r"[a-f0-9]{40}\Z")
SHA64 = re.compile(r"[a-f0-9]{64}\Z")
MIN_WORKSPACE_FREE_BYTES = 32 * 1024**3


PROVENANCE_ROOT = Path("/workspace/ivanka-exploratory-ten-20261121/receipts")


def verified_receipt(item, evidence, kind, provenance_root=None):
    """A digest alone is NOT evidence that a built image or pilot exists.

    ``provenance_root`` lets callers verify an isolated registry copy against
    that copy's receipts instead of the deployed provenance root.
    """
    if not isinstance(evidence, dict):
        return False
    name, expected = evidence.get("path"), evidence.get("sha256")
    if (not isinstance(name, str) or not isinstance(expected, str)
            or not SHA64.fullmatch(expected)):
        return False
    try:
        path = Path(name).resolve(strict=True)
        root = Path(PROVENANCE_ROOT if provenance_root is None
                    else provenance_root).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            return False
        blob = path.read_bytes()
        if hashlib.sha256(blob).hexdigest() != expected:
            return False
        data = json.loads(blob)
    except (OSError, ValueError, TypeError):
        return False
    if (data.get("schema") != "ivanka.exploratory." + kind + ".receipt.v1"
            or data.get("tool_id") != item["id"]
            or data.get("source_commit") != item["source_commit"]
            or data.get("adapter_commit") != item.get("adapter_commit")
            or data.get("image_sha256") != item["image_sha256"]
            or data.get("qualifying") is not False):
        return False
    if kind == "image":
        binary = data.get("native_binary_sha256")
        return isinstance(binary, str) and bool(SHA64.fullmatch(binary))
    if kind == "pilot":
        return all(isinstance(data.get(cohort), dict)
                   and data[cohort].get("source_input_sha256")
                   and data[cohort].get("status") in {"success", "failure"}
                   for cohort in ("physical", "synthetic"))
    if kind == "benchmark":
        return data.get("completed_nonqualifying_cohort") is True
    return False


def checked_structure(path, *, provenance_root=None):
    """Validate global roster/resource policy and each candidate's shape.

    Per-candidate receipt proof is deliberately excluded: one unavailable
    receipt must not stop an unrelated certified peer or the remap arm. Use
    ``checked`` for strict attestation and ``proven`` for per-tool admission.
    """
    data = json.loads(Path(path).read_text())
    candidates = data["candidates"]
    policy = data["policy"]
    names = [item["id"] for item in candidates]
    # There is no project-specific incremental-storage ceiling in the PX
    # contract. A legacy `total_incremental_storage_bytes` field in a
    # historical registry is accepted and ignored: its bytes are never
    # rewritten and no frozen policy is claimed to have changed.
    if (data["schema"] != "ivanka.exploratory.assemblers.v1"
            or data["qualifying"] is not False or len(names) != 10
            or set(names) != EXPERIMENTAL or len(set(names)) != len(names)
            or set(data["baseline_assemblers"]) != ORIGINAL
            # Founder Intent 018: free-space reserve field is no longer a gate.
            or policy["dedicated_image_store_root"] != "/workspace/ivanka-exploratory-podman-20261121"
            or policy["dedicated_podman_storage_conf"] != "/workspace/ivanka-exploratory-ten-20261121/storage.conf"
            or policy["max_concurrent_exploratory_workers"] != 1
            or policy["max_container_wall_seconds"] != 2400
            or policy["max_sampled_process_tree_rss_bytes"] != 4_000_000_000
            or not SHA64.fullmatch(policy["frozen_seven_manifest_sha256"])):
        raise ValueError("exploratory-only roster or resource policy drift")
    blocked = data.get("blocked_original_candidates")
    if (not isinstance(blocked, list)
            or {entry.get("id") for entry in blocked} != {"vicuna", "pehaplo"}
            or len(blocked) != 2):
        raise ValueError("lost original exploratory blockers")
    expected_replacement = {"vicuna": "soapdenovo2", "pehaplo": "fermi-lite"}
    for entry in blocked:
        if (entry.get("replacement") != expected_replacement[entry["id"]]
                or entry.get("status") != "source-only-infeasible"
                or entry.get("qualifying") is not False
                or entry.get("not_qualifying") is not True
                or entry.get("image_sha256") is not None
                or not SHA40.fullmatch(entry.get("source_commit", ""))
                or not entry.get("blocked_reasons")):
            raise ValueError("original source blocker was weakened")
    for replacement, license_id, license_path, blocked_id in (
            ("soapdenovo2", "GPL-3.0", "LICENSE", "vicuna"),
            ("fermi-lite", "MIT", "LICENSE.txt", "pehaplo")):
        entry = next(x for x in candidates if x["id"] == replacement)
        if (entry.get("source_license") != license_id
                or entry.get("license_path") != license_path
                or entry.get("replaces_blocked") != blocked_id):
            raise ValueError("license or substitution proof lost: " + replacement)
    branches = data.get("adapter_branch_commits")
    baseline = data.get("adapter_baseline_commit")
    if (not isinstance(branches, dict) or set(branches) != EXPERIMENTAL
            or not isinstance(baseline, str)
            or not SHA40.fullmatch(baseline)
            or sum(value is not None for value in branches.values()) != 10
            or any(value is not None and (not isinstance(value, str)
                   or not SHA40.fullmatch(value))
                   for value in branches.values())):
        raise ValueError("missing/invalid independent MiCall adapter source pins")
    for item in candidates:
        item = dict(item, adapter_commit=branches[item["id"]])
        src, img = item["source_commit"], item["image_sha256"]
        if (item["qualifying"] is not False or item["status"] not in
                ("proposed", "source-pinned", "image-pinned", "pilot", "benchmarked")
                or not item["source_repo"].startswith("https://github.com/")
                or (src is not None and not SHA40.fullmatch(src))
                or (img is not None and not SHA64.fullmatch(img))
                or (item["status"] in ("image-pinned", "pilot", "benchmarked")
                    and (src is None or img is None))
                or (item["status"] == "source-pinned" and (src is None or img is not None))
                or (item["status"] == "proposed" and (src is not None or img is not None))):
            raise ValueError("unproven or qualifying explorer: " + item["id"])
    return data


def _proof_gap(item, provenance_root=None):
    """First missing/mismatched receipt for a candidate, or None if proven."""
    if item["status"] in ("image-pinned", "pilot", "benchmarked"):
        if (item.get("adapter_commit") is None
                or not verified_receipt(
                    item, item.get("image_evidence"), "image", provenance_root)):
            return "no source-bound image proof: " + item["id"]
    if item["status"] in ("pilot", "benchmarked"):
        if not verified_receipt(item, item.get("pilot_evidence"),
                                "pilot", provenance_root):
            return "no genuine paired-FASTQ pilot proof: " + item["id"]
    if item["status"] == "benchmarked":
        if not verified_receipt(item, item.get("benchmark_evidence"),
                                "benchmark", provenance_root):
            return "no nonqualifying benchmark proof: " + item["id"]
    return None


def _bound(data, item):
    return dict(item, adapter_commit=data["adapter_branch_commits"][item["id"]])


def proven(data, name, *, provenance_root=None):
    """True only when this candidate's status and bound receipts all verify."""
    item = next((x for x in data["candidates"] if x["id"] == name), None)
    if item is None or item.get("status") not in ("pilot", "benchmarked"):
        return False
    return _proof_gap(_bound(data, item), provenance_root) is None


def checked(path, *, provenance_root=None):
    """Strict attestation: every candidate's receipts must verify."""
    data = checked_structure(path, provenance_root=provenance_root)
    for item in data["candidates"]:
        gap = _proof_gap(_bound(data, item), provenance_root)
        if gap is not None:
            raise ValueError(gap)
    return data


def build_eligible(data, name):
    """A certified OCI image exists; this says nothing about a pilot."""
    return next(x for x in data["candidates"] if x["id"] == name)["status"] in (
        "image-pinned", "pilot", "benchmarked")


def cohort_eligible(data, name):
    """Only a genuine two-cohort pilot may enter a result-bearing arm."""
    return next(x for x in data["candidates"] if x["id"] == name)["status"] in (
        "pilot", "benchmarked")


def eligible(data, name):
    """Backward-compatible build-stage check; cohort gates use cohort_eligible."""
    return build_eligible(data, name)
