"""Resumable, reference-blind cohort planner for NONQUALIFYING PX explorers.

This module is deliberately inert: it builds a verified queue of per-case arms,
attests immutable receipts and exports only public aliases. It never launches a
MiCall process. Execution belongs to the PR411 guarded single-worker launcher
and is wired in by ``px_supervisor`` only after image-agent handoff.
"""
import csv
import fcntl
from contextlib import contextmanager
import hashlib
import json
import math
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from benchmarks.milestone198 import MANIFEST_SHA256 as PHYSICAL_MANIFEST_SHA256

from . import exploratory_policy, exploratory_space
from . import px_timing_semantics as timing
from .px_ram_semantics import (METHOD_KEY, SCOPE_KEY, VERSION_KEY, attested,
                               observed_mib)

SCHEMA = "ivanka.px.cohort.plan.v1"
RECEIPT_SCHEMA = "ivanka.px.case.receipt.v1"
CHECKPOINT_SCHEMA = "ivanka.px.cohort.checkpoint.v1"
INDEX_SCHEMA = "ivanka.px.case.receipt-index.v1"
RESULT_SCHEMA = "ivanka.exploratory.per-sample.v1"
# MiCall remap is a NONQUALIFYING diagnostic arm. It participates in the
# same neutral catch-up policy as every other PX method. It never enters qualification.
REMAP_TOOL_ID = "micall-remap"
REMAP_REGISTRY_NAME = "remap-scheduling-registry.json"
REMAP_RECEIPT_DIR = "remap/receipts"
REMAP_TERMINAL_STATUSES = frozenset(("measured", "failed", "unavailable"))
# Founder correction 2026-11-29: remap requires the ORIGINAL frozen upstream
# MiCall BASE image with an INDEPENDENT attestation of its exact identity and
# installed source. The coordinator/YCFl misidentified da795bbb as that base;
# it is explicitly FORBIDDEN, as is any image carrying the real
# org.ottojung.micall.assembler=ivanka label. The live config has only a
# maintainer label; no OCI revision label is invented or required. Remap stays
# DISABLED until a valid contract and a separate installed-source proof exist.
REMAP_BASE_CONTRACT_SCHEMA = "ivanka.px.remap.frozen-base.v1"
REMAP_FORBIDDEN_FIELD = "forbidden_image_ids"
REMAP_OLD_IMAGE_ID = (
    "da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad")
REMAP_UPSTREAM_SOURCE_COMMIT = "8458f9e5d34c39a6694b1fb6a40e055d7ce89553"
REMAP_UPSTREAM_MANIFEST_SHA256 = (
    "d161883f540f2aa188efac5107fb2797cd351e0268e6c5fb4144de81f1115dda")
REMAP_UPSTREAM_CONFIG_SHA256 = (
    "e48989b92e8e2bc9574f98437f567c5704575f56d9efe1d9b0211eedd9c53c0d")
REMAP_UPSTREAM_ATTEST_MANIFEST_SHA256 = (
    "dea411c52ee76b148ef637807107074769251d1ebc426179ca7e6d1a3aa2c686")
REMAP_UPSTREAM_SLSA_SHA256 = (
    "cf986fb2296e040a39d5d80e4663b04d23d37c57ca5cefaa3b284b8f0f4a2b82")
REMAP_UPSTREAM_ROOTFS_LAYERS_SHA256 = (
    "b71f0cf015ca8186bed86356a5fd41997a8a67b7be872d1ac9c60ca173e98d09")
REMAP_UPSTREAM_SOURCE_URL = "https://github.com/cfe-lab/MiCall"
REMAP_UPSTREAM_WORKFLOW_REF = (
    "cfe-lab/MiCall/.github/workflows/build-and-test.yml@refs/heads/master")
REMAP_UPSTREAM_WORKFLOW_SHA = "8458f9e5d34c39a6694b1fb6a40e055d7ce89553"
REMAP_LABEL_ASSEMBLER = "org.ottojung.micall.assembler"
REMAP_INSTALLED_PROOF_SCHEMA = "ivanka.px.remap.installed-source.v1"
REMAP_INSTALLED_PROOF_METHOD = "in-image-source-bytes-v1"
REMAP_RECOVERED_RECORD_SHA = "78ff052721499af9c1129d62e14b22d6bce000f8ac7353f4a5b5b33dff64e263"
SITE_EVIDENCE = (Path(__file__).resolve().parents[2]
                 / "site" / "bench" / "data" / "assembler-evidence.json")
REMAP_INFRA_FAILURE_REASONS = frozenset((
    "missing_exit_status", "watchdog_failed", "heartbeat_missing",
    "authorization_rejected", "exclusive_slot", "reserve",
    "startup_not_ready", "identity_lost"))



PHYSICAL_COUNT = 198
SYNTHETIC_COUNT = 464
MAX_SAMPLES = PHYSICAL_COUNT + SYNTHETIC_COUNT
EXPECTED_COUNTS = {"physical": PHYSICAL_COUNT, "synthetic": SYNTHETIC_COUNT}
COHORTS = ("physical", "synthetic")
ALIAS = re.compile(r"^PX-([RH])([0-9]{3})\Z")
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
PRIVATE = re.compile(r"/workspace/|/home/|\.fastq|patient[-_]?id", re.IGNORECASE)
# Keys that could let truth or a scoring reference steer an assembler arm.
FORBIDDEN_CASE_KEYS = re.compile(
    r"truth|reference|hxb2|subtype|panel|ancestry|score|scorer|psi|rank",
    re.IGNORECASE)
TERMINAL_OUTCOMES = frozenset(("success", "failure"))
# Infrastructure failures preserve attempts and may be retried boundedly.
# Keep the exact guard reason; missing proof is not an assembler failure.
INFRASTRUCTURE_FAILURE_REASONS = frozenset((
    "disk_stop", "measurement_unavailable", "identity_lost",
    "binding_unavailable", "inspection_unavailable", "lease_unavailable",
    "teardown_unverified", "pilot_cleanup_unverified",
    "natural_exit_unverified", "watchdog_fail_closed",
    "watchdog_evidence_unreadable",
))
FAILURE_REASONS = INFRASTRUCTURE_FAILURE_REASONS | frozenset((
    "error", "timeout", "no_contigs", "no_final_max",
    "wall_limit", "observed_rss_limit",
))
MAX_INFRA_ATTEMPTS = 2
# One explicit, separately authorized attempt after the fixed budget is spent.
AUTHORIZED_EXTRA_ATTEMPT = MAX_INFRA_ATTEMPTS + 1
MAX_RESERVE = 4 * 1024**3
MIN_RESERVE = 1024**3
# MiCall's frozen final MAX consensus artifact, never a raw assembler contig.
MAX_ARTIFACT = "conseq.csv"
# The original v6 synthetic cohort is the authority for H001..H464 ordering.
SYNTHETIC_COHORT = Path(__file__).resolve().parents[1] / (
    "expanded/references/mixed-464-v6-cohort.json")
SYNTHETIC_COHORT_SHA256 = (
    "90990f6109553347d37f7754cde63398a4dce57c388f90c2ce4b648530bfdfe4")


def sha256_file(path):
    """Hash a file by streaming; never trust a caller-supplied digest."""
    target = Path(path).resolve(strict=True)
    if not target.is_file():
        raise ValueError("hashed arm input is not a regular file")
    digest = hashlib.sha256()
    with target.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def peak_ram_fields(source):
    """Copy sampler attestation from a monitor record into a receipt."""
    if not isinstance(source, dict):
        return {}
    fields = {key: source[key] for key in (METHOD_KEY, VERSION_KEY, SCOPE_KEY)
              if key in source}
    if fields and attested(fields) and source.get("peak_rss_bytes") is not None:
        fields["peak_ram_observed_mib"] = observed_mib(source["peak_rss_bytes"])
    return fields


def peak_ram_observed_mib(receipt):
    """Convert an immutable receipt's observed RSS to a public MiB metric."""
    value = receipt.get("peak_rss_bytes") if isinstance(receipt, dict) else None
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("observed peak RSS is not numeric")
    if not math.isfinite(value) or value < 0:
        raise ValueError("observed peak RSS is not finite and non-negative")
    if not attested(receipt):
        # Only method, version and whole-container scope together make the
        # reading comparable; partial or legacy samplers never do.
        return None
    return round(value / 1048576, 6)


def write_resource(root, arm, receipt):
    """Publish comparable resource evidence for every terminal arm."""
    path = Path(root) / "results" / (receipt_id(arm) + "-resource.json")
    record = {
        "schema": "ivanka.px.arm-resource.v1", "tool_id": arm["tool_id"],
        "cohort": arm["cohort"], "alias": arm["alias"],
        "outcome": receipt["outcome"], "attempt": receipt.get("attempt", 1),
        "peak_rss_bytes": receipt.get("peak_rss_bytes"),
    }
    if receipt.get("kernel_accounting") is not None:
        record["kernel_accounting"] = receipt["kernel_accounting"]
    record.update(peak_ram_fields(receipt))
    from .px_ram_semantics import stop_observation
    record.update(stop_observation(receipt))
    record.update({
        "peak_ram_observed_mib": peak_ram_observed_mib(receipt),
        "measurement_present": receipt.get("peak_rss_bytes") is not None,
    })
    _assert_public(record)
    return path, _atomic_json(path, record)


def _json_bytes(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _assert_public(obj):
    """Refuse private paths or identities in any exportable structure."""
    if PRIVATE.search(_json_bytes(obj).decode()):
        raise ValueError("private identifier in public PX cohort data")


def _atomic_write(path, data):
    """Publish bytes by rename so readers never observe a partial checkpoint."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name("." + target.name + "." + uuid.uuid4().hex)
    with temp.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, target)
    directory = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _atomic_json(path, obj):
    _atomic_write(path, _json_bytes(obj))
    return sha256_file(path)


def _alias(position, cohort):
    """One-based original Assembler Bench alias, never a pilot ordinal.

    Physical aliases follow sorted physical manifest sample names; synthetic
    aliases follow sorted v6 cohort case IDs. ``position`` is the 1-based rank
    in that original ordering.
    """
    if not 1 <= position <= EXPECTED_COUNTS[cohort]:
        raise ValueError("public alias position out of cohort range")
    return f"PX-{'R' if cohort == 'physical' else 'H'}{position:03d}"


def canonical_aliases(source_ids, cohort):
    """Map private source identities to their canonical public aliases."""
    ordered = sorted(source_ids)
    if len(set(ordered)) != len(ordered):
        raise ValueError("duplicated source identity in PX cohort source")
    return {source_id: _alias(position, cohort)
            for position, source_id in enumerate(ordered, 1)}


@dataclass(frozen=True)
class CasePair:
    """Private source identity and reads bound to a canonical public alias."""

    source_id: str
    alias: str
    cohort: str
    r1: Path
    r2: Path
    seeds: Path = None
    seeds_provenance: dict = None

    def input_hashes(self):
        hashes = {"R1": sha256_file(self.r1), "R2": sha256_file(self.r2)}
        if self.seeds is not None:
            hashes["seeds"] = sha256_file(self.seeds)
        return hashes

    def public(self):
        return {"alias": self.alias, "cohort": self.cohort,
                "input_sha256": self.input_hashes()}


def _physical_sample_ids(path):
    """Read the original manifest only after its pinned SHA-256 verifies."""
    if sha256_file(path) != PHYSICAL_MANIFEST_SHA256:
        raise ValueError("original physical manifest SHA256 changed")
    with Path(path).open(newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if len(rows) != PHYSICAL_COUNT or len({row["sample"] for row in rows}) != PHYSICAL_COUNT:
        raise ValueError("original physical manifest is not the 198-case cohort")
    return {row["sample"] for row in rows}


def _synthetic_case_hashes(path):
    """Return v6 case-ID read digests only after its pinned SHA-256 verifies."""
    if sha256_file(path) != SYNTHETIC_COHORT_SHA256:
        raise ValueError("original v6 synthetic cohort SHA256 changed")
    cases = json.loads(Path(path).read_bytes())["cases"]
    if len(cases) != SYNTHETIC_COUNT or len({case["id"] for case in cases}) != SYNTHETIC_COUNT:
        raise ValueError("original v6 cohort is not the 464-case cohort")
    return {case["id"]: {"R1": case["sha256"]["reads/R1.fastq.gz"],
                         "R2": case["sha256"]["reads/R2.fastq.gz"]}
            for case in cases}


class CohortSource:
    """Private read pairs bound to one-based original Assembler Bench aliases."""

    def __init__(self, physical, synthetic, *, physical_manifest=None,
                 synthetic_cohort=None, attested_inputs=None):
        self._cases = {"physical": list(physical), "synthetic": list(synthetic)}
        self._manifest = physical_manifest
        self._cohort = synthetic_cohort
        self._attested = attested_inputs or {}
        self.validate()

    def validate(self, *, collect_hashes=False):
        """Validate each case; reuse the exact verified hash within this call.

        Do not persist a hash cache: a later plan must re-read the inputs.
        """
        hashes = {}
        for cohort in COHORTS:
            cases = self._cases[cohort]
            if len(cases) != EXPECTED_COUNTS[cohort]:
                raise ValueError("cohort size differs from the canonical PX queue")
            ids = [case.source_id for case in cases]
            canonical = canonical_aliases(ids, cohort)
            expected_inputs = self._expected_inputs(cohort, ids)
            for case in cases:
                if case.alias != canonical[case.source_id] or case.cohort != cohort:
                    # Aliases are derived from original source ordering, never
                    # from the order in which pilot arms happened to run.
                    raise ValueError("public alias is not the canonical original alias")
                if not case.r1.is_file() or not case.r2.is_file():
                    raise ValueError("paired FASTQ input is missing")
                if expected_inputs is not None or collect_hashes:
                    actual = case.input_hashes()
                    if (expected_inputs is not None
                            and actual != expected_inputs.get(case.source_id)):
                        raise ValueError("attested paired input SHA mismatch for " + case.alias)
                    if collect_hashes:
                        hashes[(cohort, case.alias)] = actual
                if case.seeds is not None and case.seeds_provenance != {
                        "kind": "read-derived", "sample_alias": case.alias}:
                    # Only same-sample read-derived seeds may enter an arm.
                    raise ValueError("seed provenance is not read-derived same-sample")
        return hashes if collect_hashes else None

    def _expected_inputs(self, cohort, ids):
        if (cohort == "physical" and self._manifest is not None
                and _physical_sample_ids(self._manifest) != set(ids)):
            raise ValueError("physical source identity differs from original manifest")
        if cohort == "synthetic" and self._cohort is not None:
            indexed = _synthetic_case_hashes(self._cohort)
            if set(indexed) != set(ids):
                raise ValueError("synthetic source identity differs from original cohort")
            return indexed
        attested = self._attested.get(cohort)
        if attested is not None:
            if set(attested) != set(ids):
                raise ValueError("attested input identity differs from cohort source")
            return attested
        return None

    def cases(self, cohort):
        return list(self._cases[cohort])

    def case(self, cohort, alias):
        return next(case for case in self._cases[cohort] if case.alias == alias)

    def public_view(self):
        view = {cohort: [case.public() for case in self._cases[cohort]]
                for cohort in COHORTS}
        _assert_public(view)
        return view


def _tool_rows(registry, *, provenance_root=None):
    data = exploratory_policy.checked(registry, provenance_root=provenance_root)
    tools = []
    for item in data["candidates"]:
        if not exploratory_policy.cohort_eligible(data, item["id"]):
            continue
        tools.append({"id": item["id"], "source_commit": item["source_commit"],
                      "adapter_commit": data["adapter_branch_commits"][item["id"]],
                      "image_sha256": item["image_sha256"]})
    # An empty ordinary roster is legitimate when only the opt-in remap arm is
    # runnable; build_plan still binds its remap arms and the supervisor admits
    # them from verified receipts. Do not fail closed before that can happen.
    return data, tools


def receipt_id(arm):
    return f"{arm['tool_id']}-{arm['cohort']}-{arm['alias']}"


def receipt_path(root, arm):
    return Path(root) / "receipts" / (receipt_id(arm) + ".json")


def attempt_path(root, arm, attempt):
    return Path(root) / "receipts" / "attempts" / (
        receipt_id(arm) + f".attempt-{attempt:03d}.json")


def index_path(root):
    return Path(root) / "receipts" / "index.json"


@contextmanager
def receipt_transaction(root, *, write=False):
    """Serialize canonical receipt/index transactions, not computation.

    The lock inode is stable and never renamed. Legacy immutable archives
    have no lock and need no mutation when read. A first writer creates the
    lock before publishing any bytes; a racing legacy read still fails
    closed on a digest mismatch. Deployments create the lock before enabling
    concurrent dispatch. Archive transitions retain their exclusive worker
    boundary and must not race live writers.
    """
    target = Path(root) / ".receipt-index.lock"
    if target.is_symlink():
        raise ValueError("receipt transaction lock is a symbolic link")
    if not write and not target.exists():
        yield
        return
    flags = os.O_RDWR | os.O_CREAT if write else os.O_RDONLY
    fd = os.open(target, flags | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)


def arm_from_receipt(root, identifier):
    """Recover canonical arm identity from an indexed terminal receipt."""
    with receipt_transaction(root):
        return _arm_from_receipt(root, identifier)


def _arm_from_receipt(root, identifier):
    entries = _load_index(root)
    if identifier not in entries:
        return None
    path = Path(root) / "receipts" / (identifier + ".json")
    if not path.is_file() or sha256_file(path) != entries[identifier]:
        raise ValueError("PX receipt is unindexed or changed")
    data = json.loads(path.read_bytes())
    if data.get("schema") != RECEIPT_SCHEMA or data.get("terminal") is not True:
        raise ValueError("PX receipt is not terminal")
    return {key: data[key] for key in (
        "tool_id", "cohort", "alias", "input_sha256", "source_commit",
        "adapter_commit", "image_sha256")}


def _load_index(root):
    path = index_path(root)
    if not path.is_file():
        return {}
    data = json.loads(path.read_bytes())
    if data.get("schema") != INDEX_SCHEMA or not isinstance(data.get("entries"), dict):
        raise ValueError("PX receipt index is invalid")
    return data["entries"]


def _write_index(root, entries):
    return _atomic_json(index_path(root), {"schema": INDEX_SCHEMA, "entries": entries})


def _verify_receipt_data(data, arm):
    for key, expected in (("schema", RECEIPT_SCHEMA), ("tool_id", arm["tool_id"]),
                          ("cohort", arm["cohort"]), ("alias", arm["alias"]),
                          ("source_commit", arm["source_commit"]),
                          ("adapter_commit", arm["adapter_commit"]),
                          ("image_sha256", arm["image_sha256"])):
        if data.get(key) != expected:
            raise ValueError("PX receipt identity drift: " + key)
    if (data.get("qualifying") is not False or data.get("terminal") is not True
            or data.get("outcome") not in TERMINAL_OUTCOMES
            or data.get("input_sha256") != arm["input_sha256"]):
        raise ValueError("PX receipt is incomplete or not terminal")
    attempt = data.get("attempt", 1)
    if (not isinstance(attempt, int) or attempt < 1
            or attempt > AUTHORIZED_EXTRA_ATTEMPT):
        raise ValueError("PX receipt attempt is invalid")
    if data["outcome"] == "success":
        if not SHA256.fullmatch(data.get("output_sha256") or ""):
            raise ValueError("successful PX receipt lacks hashed final MAX output")
    elif data.get("failure_reason") not in FAILURE_REASONS:
        raise ValueError("failed PX receipt lacks a classified reason")
    # A partial or unpinned timing label is not a comparable runtime proof.
    if timing.has_proof_keys(data) and not timing.attested(data):
        raise ValueError("PX receipt timing proof is incomplete or unpinned")
    from .px_ram_semantics import stop_observation
    stop_observation(data)
    _assert_public(data)
    return data


def verify_receipt(root, arm):
    """Only a content-hashed, terminal, pin-bound receipt can end an arm."""
    with receipt_transaction(root):
        return _verify_receipt(root, arm)


def _verify_receipt(root, arm):
    path = receipt_path(root, arm)
    if not path.is_file():
        return None
    recorded = _load_index(root).get(receipt_id(arm))
    blob = path.read_bytes()
    if not isinstance(recorded, str) or sha256_file(path) != recorded:
        raise ValueError("PX case receipt is unindexed or changed")
    data = _verify_receipt_data(json.loads(blob), arm)
    attempt = data.get("attempt", 1)
    for prior_attempt in range(1, min(attempt, AUTHORIZED_EXTRA_ATTEMPT)):
        preserved = attempt_path(root, arm, prior_attempt)
        if not preserved.is_file():
            raise ValueError("versioned retry missing preserved original failure")
        prior = _verify_receipt_data(json.loads(preserved.read_bytes()), arm)
        # A few preserved original failures predate the explicit attempt
        # field. Bind such a legacy file only to the canonical attempt-001
        # slot; every strict outcome/reason/hash check still applies.
        recorded_attempt = prior.get("attempt")
        if recorded_attempt is None:
            if prior_attempt != 1:
                raise ValueError("only infrastructure failures may be retried")
            recorded_attempt = prior_attempt
        if (recorded_attempt != prior_attempt
                or prior.get("outcome") != "failure"
                or prior.get("failure_reason") not in INFRASTRUCTURE_FAILURE_REASONS):
            raise ValueError("only infrastructure failures may be retried")
    if attempt == AUTHORIZED_EXTRA_ATTEMPT:
        from . import px_retry_authorization as authz
        if authz.verify_spent(root, arm) is None:
            raise ValueError("extra PX attempt is not authorized or consumed")
    return data


def _write_canonical_receipt(root, arm, receipt):
    digest = _atomic_json(receipt_path(root, arm), receipt)
    entries = _load_index(root)
    entries[receipt_id(arm)] = digest
    _write_index(root, entries)
    return receipt


def record_outcome(root, arm, output_path, outcome, seconds=None, peak_rss=None,
                   failure_reason=None, runner_receipt_sha256=None,
                   runner_attestation=None):
    """Serialize duplicate prevention, retry history, receipt and index update."""
    Path(root).mkdir(parents=True, exist_ok=True)
    with receipt_transaction(root, write=True):
        return _record_outcome(root, arm, output_path, outcome, seconds, peak_rss,
                               failure_reason, runner_receipt_sha256,
                               runner_attestation)


def _record_outcome(root, arm, output_path, outcome, seconds=None, peak_rss=None,
                    failure_reason=None, runner_receipt_sha256=None,
                    runner_attestation=None):
    """Write an immutable terminal receipt; preserve original infra failures.

    Sampler and timer attestations are read only from the runner's bound
    evidence, never from dispatch metadata or post-hoc side files.
    """
    existing = _verify_receipt(root, arm)
    attempt = 1
    if existing is not None:
        previous = existing.get("attempt", 1)
        failed_infra = (existing.get("outcome") == "failure"
                        and existing.get("failure_reason")
                        in INFRASTRUCTURE_FAILURE_REASONS)
        if failed_infra and previous < MAX_INFRA_ATTEMPTS:
            original = attempt_path(root, arm, 1)
            if not original.is_file():
                _atomic_write(original, _json_bytes(existing))
            attempt = previous + 1
        elif failed_infra and previous == MAX_INFRA_ATTEMPTS:
            from . import px_retry_authorization as authz
            if authz.verify_spent(root, arm) is None:
                raise ValueError("exhausted PX arm may not be retried without consumed authorization")
            original = attempt_path(root, arm, previous)
            if not original.is_file():
                _atomic_write(original, _json_bytes(existing))
            attempt = AUTHORIZED_EXTRA_ATTEMPT
        else:
            raise ValueError("terminal PX arm may not be recomputed or overwritten")
    if outcome not in TERMINAL_OUTCOMES:
        raise ValueError("outcome must be terminal")
    if outcome == "success" and Path(output_path).name != MAX_ARTIFACT:
        raise ValueError("outcome must hash the final MAX consensus artifact")
    receipt = {
        "schema": RECEIPT_SCHEMA, "tool_id": arm["tool_id"],
        "cohort": arm["cohort"], "alias": arm["alias"],
        "source_commit": arm["source_commit"],
        "adapter_commit": arm["adapter_commit"],
        "image_sha256": arm["image_sha256"], "qualifying": False,
        "input_sha256": arm["input_sha256"], "outcome": outcome,
        "output_sha256": sha256_file(output_path) if outcome == "success" else None,
        "seconds": seconds, "peak_rss_bytes": peak_rss,
        "failure_reason": failure_reason,
        "runner_receipt_sha256": runner_receipt_sha256, "terminal": True,
        "attempt": attempt,
    }
    # Only a complete whole-container attestation from the runner may mark an
    # immutable receipt; a partial or legacy label stays absent so comparable
    # publication is never implied by an unverified method.
    if isinstance(runner_attestation, dict) and runner_attestation.get("kernel_accounting") is not None:
        receipt["kernel_accounting"] = runner_attestation["kernel_accounting"]
    fields = peak_ram_fields(runner_attestation)
    if attested(fields):
        receipt.update(fields)
    clock = timing.timing_fields(runner_attestation)
    if clock and outcome != "success":
        raise ValueError("failed arm cannot claim runtime attestation")
    receipt.update(clock)
    from .px_ram_semantics import stop_observation
    if isinstance(runner_attestation, dict) and "resource_stop_observation" in runner_attestation:
        receipt.update(stop_observation(dict(
            receipt, resource_stop_observation=runner_attestation["resource_stop_observation"])))
    if outcome == "success" and (isinstance(seconds, bool)
                                 or not isinstance(seconds, (int, float))
                                 or not math.isfinite(seconds) or seconds <= 0):
        raise ValueError("successful arm needs a finite positive runtime")
    # An observed peak is retained for failed arms as well; null is honest
    # when monitoring never produced a measurement.
    if peak_rss is not None:
        if (isinstance(peak_rss, bool) or not isinstance(peak_rss, (int, float))
                or not math.isfinite(peak_rss) or peak_rss < 0):
            raise ValueError("observed peak RSS is invalid")
    if outcome == "failure" and failure_reason not in FAILURE_REASONS:
        raise ValueError("unclassified failure is never terminal")
    _assert_public(receipt)
    if attempt > 1:
        preserved = attempt_path(root, arm, attempt)
        expected = _json_bytes(receipt)
        if preserved.is_file():
            if preserved.read_bytes() != expected:
                raise ValueError("preserved attempt receipt changed")
        else:
            _atomic_write(preserved, expected)
    return _write_canonical_receipt(root, arm, receipt)


def remap_registry_path(root):
    """Persistent, opt-in remap scheduling registry beside the PX receipts."""
    return Path(root) / REMAP_REGISTRY_NAME


def remap_receipt_path(root, alias):
    """Reuse the guarded remap controller's immutable per-case receipt."""
    return Path(root) / REMAP_RECEIPT_DIR / (alias + ".json")


def verify_remap_receipt_data(receipt, arm):
    """Validate a complete guarded receipt against an exact arm identity."""
    from . import remap_runner
    if not isinstance(receipt, dict):
        return None
    alias = arm["alias"]
    inputs, image, source = (receipt.get("inputs"), receipt.get("image"),
                             receipt.get("source"))
    expected_cohort = ("real" if arm["cohort"] == "physical" else "synthetic")
    def _canon_digest(value):
        if not isinstance(value, str):
            return None
        return value[7:] if value.startswith("sha256:") else value

    image_digest = arm.get("image_sha256")
    expected_digest = arm.get("image_digest") or remap_runner.IMAGE_DIGEST
    wrong_image = (not isinstance(image, dict)
                   or image.get("id") == REMAP_OLD_IMAGE_ID
                   or image.get("id") != image_digest
                   or _canon_digest(image.get("digest")) != _canon_digest(expected_digest)
                   or (isinstance(image.get("labels"), dict)
                       and image["labels"].get(REMAP_LABEL_ASSEMBLER)
                       == "ivanka")
                   or "sha256" in image)
    wrong_source = (not isinstance(source, dict)
                    or source.get("commit") != arm.get("source_commit"))
    infra_no_cid = (receipt.get("status") == "failed"
                    and receipt.get("failure_reason")
                    in REMAP_INFRA_FAILURE_REASONS)
    binding = inputs.get("original_input_binding") if isinstance(inputs, dict) else None
    wrong_binding = False
    if binding is not None:
        from . import remap_guarded_exec as gexec
        wrong_binding = (not isinstance(binding, dict)
                         or binding.get("alias") != alias
                         or binding.get("cohort") != expected_cohort
                         or binding.get("source_verified") is not True
                         or binding.get("original_manifest_sha256")
                         != gexec.ORIGINAL_MANIFEST_SHA256
                         or binding.get("read_sha256")
                         != inputs.get("read_sha256"))
    if (receipt.get("schema") != remap_runner.RECEIPT_SCHEMA
            or receipt.get("alias") != alias
            or receipt.get("cohort") != expected_cohort
            or receipt.get("status") not in REMAP_TERMINAL_STATUSES
            or receipt.get("qualification_claim") != "NONE"
            or receipt.get("de_novo") is not False
            or not isinstance(inputs, dict) or wrong_image or wrong_source
            or wrong_binding
            # The CLI binds a ONE-case manifest (runner.input_manifest([case])),
            # not the whole-cohort registry manifest. Verify that exact digest.
            or inputs.get("canonical_manifest_sha256")
            != arm.get("manifest_sha256")
            or inputs.get("read_sha256") != arm.get("input_sha256")
            or infra_no_cid):
        return None
    binding = dict(receipt)
    binding.pop("receipt_sha256", None)
    if receipt.get("receipt_sha256") != remap_runner.digest(binding):
        return None
    return receipt


def verify_remap_receipt(root, arm):
    """Read and validate the immutable receipt published for one remap arm."""
    path = remap_receipt_path(root, arm["alias"])
    if not path.is_file() or path.is_symlink():
        return None
    try:
        receipt = json.loads(path.read_bytes())
    except (OSError, ValueError, UnicodeError):
        return None
    return verify_remap_receipt_data(receipt, arm)


def publish_immutable_remap_receipt(root, alias, blob):
    """Publish exact receipt bytes once: same-dir temp, fsync, link O_EXCL.

    A canonical receipt is immutable evidence. Never overwrite or replace an
    existing path; ``os.link`` fails closed if another writer won the race.
    """
    target = remap_receipt_path(root, alias)
    if target.is_symlink():
        raise ValueError("canonical remap receipt path is a symlink")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError("remap receipt already exists for " + alias)
    temp = target.with_name("." + target.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(blob)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temp, target)
        dir_fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if temp.is_file():
            temp.unlink()
    return target


def import_genuine_remap_receipt(root, arm, receipt_path):
    """Import a validated genuine remap receipt as immutable canonical evidence.

    Exact source bytes are preserved. An identical existing canonical receipt is
    accepted; any different existing receipt fails closed. No execution occurs.
    """
    source = Path(receipt_path)
    if not source.is_file() or source.is_symlink():
        raise ValueError("genuine remap receipt missing or not a regular file")
    blob = source.read_bytes()
    receipt = json.loads(blob)
    if verify_remap_receipt_data(receipt, arm) is None:
        raise ValueError("genuine remap receipt does not verify against arm")
    canonical = remap_receipt_path(root, arm["alias"])
    if canonical.is_symlink():
        raise ValueError("canonical remap receipt path is a symlink")
    if canonical.exists():
        existing_blob = canonical.read_bytes()
        if existing_blob != blob:
            raise ValueError("different canonical remap receipt already exists")
        existing = json.loads(existing_blob)
        if verify_remap_receipt_data(existing, arm) is None:
            raise ValueError("existing canonical remap receipt is invalid")
        return canonical
    written = publish_immutable_remap_receipt(root, arm["alias"], blob)
    if written.read_bytes() != blob:
        raise ValueError("imported remap receipt bytes changed")
    if verify_remap_receipt_data(json.loads(written.read_bytes()), arm) is None:
        raise ValueError("imported remap receipt failed post-write verification")
    return written


def verify_installed_source_proof(path, file_sha256, contract):
    """Require a SEPARATE genuine locally verified installed-source proof.

    Rootfs diff_ids identity is NOT installed-source proof. This durable record
    must come from an in-image byte comparison against the exact frozen upstream
    source; the registry row must hash it independently. A caller-supplied
    self-consistent record for any other image, source or workflow is rejected.
    """
    if (not isinstance(contract, dict)
            or contract.get("installed_source_proof_sha256") != file_sha256
            or path.is_symlink()):
        return False
    try:
        proof = json.loads(path.read_bytes())
    except (OSError, ValueError, TypeError):
        return False
    if (not isinstance(proof, dict)
            or proof.get("schema") != REMAP_INSTALLED_PROOF_SCHEMA
            or proof.get("image_id") != REMAP_UPSTREAM_CONFIG_SHA256
            or proof.get("oci_digest") != REMAP_UPSTREAM_MANIFEST_SHA256
            or proof.get("source_commit") != REMAP_UPSTREAM_SOURCE_COMMIT
            or proof.get("workflow_sha") != REMAP_UPSTREAM_WORKFLOW_SHA
            or proof.get("verification_method") != REMAP_INSTALLED_PROOF_METHOD
            or proof.get("verified_in_image") is not True):
        return False
    from . import remap_runner
    expected_files = {
        "sample.py": remap_runner.SAMPLE_PY_SHA256,
        "projects.json": remap_runner.PROJECTS_JSON_SHA256,
    }
    observed = proof.get("source_files_sha256")
    return (isinstance(observed, dict)
            and all(observed.get(name) == digest
                    for name, digest in expected_files.items()))


def validate_remap_base_contract(registry):
    """Fail closed unless the exact independently attested upstream base binds.

    All four artifact hashes are pinned in this module, never taken from the
    caller: a self-consistent chain for other bytes is rejected. The manifest
    config descriptor, attestation layer and subject descriptors must point at
    those exact bytes; SLSA provenance must name the exact source URL, workflow
    ref and workflow SHA; config labels must be maintainer-only; and a separate
    locally verified installed-source proof is required. The rootfs diff_ids
    hash is only rootfs identity, explicitly not an installed-source proof.
    """
    image = registry.get("image") if isinstance(registry, dict) else None
    contract = (registry.get("base_contract")
                if isinstance(registry, dict) else None)
    forbidden = contract.get(REMAP_FORBIDDEN_FIELD) if isinstance(contract, dict) else None
    if (not isinstance(image, dict)
            or not SHA256.fullmatch(str(image.get("sha256") or ""))
            or image["sha256"] == REMAP_OLD_IMAGE_ID
            or (isinstance(image.get("labels"), dict)
                and image["labels"].get(REMAP_LABEL_ASSEMBLER) == "ivanka")
            or not isinstance(contract, dict)
            or contract.get("schema") != REMAP_BASE_CONTRACT_SCHEMA
            or not isinstance(forbidden, list)
            or REMAP_OLD_IMAGE_ID not in forbidden
            or any(not SHA256.fullmatch(str(value or "")) for value in forbidden)
            or image["sha256"] in forbidden):
        return False
    # Caller-declared digests must agree with the pins; they never define them.
    if (image["sha256"] != REMAP_UPSTREAM_CONFIG_SHA256
            or contract.get("upstream_base_image_sha256")
            != REMAP_UPSTREAM_CONFIG_SHA256
            or contract.get("upstream_base_oci_digest")
            != REMAP_UPSTREAM_MANIFEST_SHA256
            or contract.get("oci_digest") != REMAP_UPSTREAM_MANIFEST_SHA256
            or contract.get("slsa_sha256") != REMAP_UPSTREAM_SLSA_SHA256
            or contract.get("attestation_manifest_sha256")
            != REMAP_UPSTREAM_ATTEST_MANIFEST_SHA256
            or contract.get("rootfs_layers_sha256")
            != REMAP_UPSTREAM_ROOTFS_LAYERS_SHA256
            or contract.get("upstream_source_commit")
            != REMAP_UPSTREAM_SOURCE_COMMIT):
        return False
    path_fields = ("manifest_path", "config_path", "attestation_manifest_path",
                   "slsa_path", "installed_source_proof_path")
    if any(not isinstance(contract.get(field), str) or not contract[field]
           for field in path_fields):
        return False
    expected_hashes = {
        "manifest": REMAP_UPSTREAM_MANIFEST_SHA256,
        "config": REMAP_UPSTREAM_CONFIG_SHA256,
        "attestation_manifest": REMAP_UPSTREAM_ATTEST_MANIFEST_SHA256,
        "slsa": REMAP_UPSTREAM_SLSA_SHA256,
    }
    try:
        digests = {}
        for name in path_fields:
            path = Path(contract[name])
            if path.is_symlink():
                return False
            digests[name[:-5]] = sha256_file(path)
        if any(digests[name] != digest
               for name, digest in expected_hashes.items()):
            return False
        manifest = json.loads(Path(contract["manifest_path"]).read_bytes())
        config = json.loads(Path(contract["config_path"]).read_bytes())
        att = json.loads(Path(contract["attestation_manifest_path"]).read_bytes())
        slsa = json.loads(Path(contract["slsa_path"]).read_bytes())
        descriptor = manifest.get("config") if isinstance(manifest, dict) else None
        if (not isinstance(descriptor, dict)
                or descriptor.get("digest")
                != "sha256:" + REMAP_UPSTREAM_CONFIG_SHA256):
            return False
        subject = att.get("subject") if isinstance(att, dict) else None
        layers = att.get("layers") if isinstance(att, dict) else None
        if (not isinstance(subject, dict)
                or subject.get("digest")
                != "sha256:" + REMAP_UPSTREAM_MANIFEST_SHA256
                or not isinstance(layers, list) or not layers):
            return False
        if any((not isinstance(layer, dict)
                or layer.get("digest")
                != "sha256:" + REMAP_UPSTREAM_SLSA_SHA256)
               for layer in layers):
            return False
        labels = (config.get("config") or {}).get("Labels") \
            if isinstance(config, dict) else None
        if (not isinstance(labels, dict) or set(labels) != {"maintainer"}
                or not isinstance(labels["maintainer"], str)
                or not labels["maintainer"].strip()
                or REMAP_LABEL_ASSEMBLER in labels
                or labels.get("assembler") == "ivanka"):
            return False
        diff_ids = config["rootfs"]["diff_ids"]
        rootfs_layers = hashlib.sha256(
            (json.dumps(diff_ids, sort_keys=True,
                        separators=(",", ":")) + "\n").encode()).hexdigest()
        if rootfs_layers != REMAP_UPSTREAM_ROOTFS_LAYERS_SHA256:
            return False
        subjects = slsa.get("subject")
        if (not isinstance(slsa, dict)
                or slsa.get("predicateType") != "https://slsa.dev/provenance/v1"
                or not isinstance(subjects, list)
                or not any(isinstance(item, dict)
                           and (item.get("digest") or {}).get("sha256")
                           == REMAP_UPSTREAM_MANIFEST_SHA256
                           for item in subjects)):
            return False
        definition = ((slsa.get("predicate") or {}).get("buildDefinition") or {})
        params = definition.get("externalParameters") or {}
        root = (params.get("request") or {}).get("root") or {}
        vcs = (root.get("request") or {}).get("args") or {}
        internal = definition.get("internalParameters") or {}
        if (vcs.get("vcs:source") != REMAP_UPSTREAM_SOURCE_URL
                or vcs.get("vcs:revision") != REMAP_UPSTREAM_SOURCE_COMMIT
                or internal.get("github_workflow_ref")
                != REMAP_UPSTREAM_WORKFLOW_REF
                or internal.get("github_workflow_sha")
                != REMAP_UPSTREAM_WORKFLOW_SHA):
            return False
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False
    return verify_installed_source_proof(
        Path(contract["installed_source_proof_path"]),
        digests["installed_source_proof"], contract)


def remap_registry(root):
    path = remap_registry_path(root)
    if not path.is_file() or path.is_symlink():
        return None, None
    try:
        from . import remap_diagnostic
        registry = remap_diagnostic.validate_registry(json.loads(path.read_bytes()))
        if not validate_remap_base_contract(registry):
            return None, sha256_file(path)  # frozen-base contract absent: BLOCKED
        return registry, sha256_file(path)
    except (OSError, ValueError, TypeError, UnicodeError):
        return None, None


def verified_remap_recovery(alias, evidence_path=None):
    """Skip a case ONLY when published evidence proves a retained recovery.

    R001's guarded execution and score recovery were published in main; a
    re-run would be needless. Every pinned field must match the published
    neutral evidence and the retained recovery-record digest. Any missing or
    drifted field fails closed (the alias stays queued).
    """
    if alias != "R001":
        return False
    path = Path(evidence_path) if evidence_path is not None else SITE_EVIDENCE
    if not path.is_file() or path.is_symlink():
        return False
    try:
        evidence = json.loads(path.read_bytes())
        remap = next(row for row in evidence["assemblers"]
                     if row.get("id") == REMAP_TOOL_ID)
        case = next(row for row in remap["cases"]
                    if row.get("canonical_alias") == alias)
    except (OSError, ValueError, TypeError, KeyError, StopIteration):
        return False
    expected = {
        "measurement_origin": "retained-run-recovery",
        "recovery_record_sha256": REMAP_RECOVERED_RECORD_SHA,
        "original_receipt_sha256": (
            "c9c68ba8ec9d924e6d59bfe9d7dfff999bc5c6211ff0ee2a8e5ecdcbe8e2a3f8"),
        "output_sha256": (
            "b981c636227dc2d7ab4dd677cbd845325c683a42ecf8eca4917bc40a995b179e"),
        "source_commit": "8458f9e5d34c39a6694b1fb6a40e055d7ce89553",
        "reference_panel_sha256": (
            "018f6ab2e28a6abbbc2ba9dbaa522a42c8c45531276530a8956489f8e21cc4a8"),
        "timer_source_sha256": (
            "c5baab15b8c54f27b5cfbaf459f8647707e1e9618577b803ee3440e3e661eb4e"),
    }
    if any(case.get(key) != value for key, value in expected.items()):
        return False
    if case.get("score") != 1005.0 or case.get("runtime_seconds") != 599.944011035:
        return False
    reads = case.get("input_sha256") or {}
    return (reads.get("R1") ==
            "680e9daf815205f166731de6b986bce3a67a1f4a83fee5dffce6b0bb7dd41862"
            and reads.get("R2") ==
            "95717103a1462813a1e05bda79b75e82f165976c62b8fd7d178cb69ca39f468f")


def remap_candidates(root, case_hashes=None, source=None, site_evidence=None):
    """Build all 662 exact remap arm identities.

    Each arm binds its OWN read pair, its one-case plan manifest digest
    (``runner.input_manifest([case])``), and for synthetic cases its own
    pinned hidden-truth manifest/fasta hash from the verified v6 cohort. An
    absent read hash or truth pin is rejected, never queued.
    """
    from types import SimpleNamespace
    from . import remap_runner as rr
    registry, registry_sha = remap_registry(root)
    if registry is None or not registry["enabled"]:
        return [], registry_sha

    if sha256_file(SYNTHETIC_COHORT) != SYNTHETIC_COHORT_SHA256:
        raise ValueError("original v6 synthetic cohort SHA256 changed")
    cohort_rows = json.loads(SYNTHETIC_COHORT.read_bytes())["cases"]
    # Bind by exact case id: canonical H-alias order is NOT cohort row order.
    synthetic_truth = {}
    for row in cohort_rows:
        truth = row["sha256"].get("hidden-truth/haplotypes.fasta")
        if SHA256.fullmatch(str(truth or "")):
            synthetic_truth[row["id"]] = truth
    source_cases = {}
    if source is not None:
        for case in source.cases("synthetic"):
            source_cases[case.alias.replace("PX-", "", 1)] = case

    arms = []
    for cohort, prefix, count in (("physical", "R", PHYSICAL_COUNT),
                                  ("synthetic", "H", SYNTHETIC_COUNT)):
        cohort_manifest = registry["inputs"]["real" if cohort == "physical"
                                    else "synthetic"]
        for index in range(1, count + 1):
            alias = f"{prefix}{index:03d}"
            hashes = (case_hashes or {}).get(
                ("physical" if cohort == "physical" else "synthetic",
                 "PX-" + alias))
            if (not isinstance(hashes, dict)
                    or not SHA256.fullmatch(str(hashes.get("R1") or ""))
                    or not SHA256.fullmatch(str(hashes.get("R2") or ""))):
                continue  # absent hash: reject, do not queue
            pair = SimpleNamespace(alias=alias,
                                   cohort=("real" if cohort == "physical"
                                           else "synthetic"),
                                   r1_sha256=hashes["R1"],
                                   r2_sha256=hashes["R2"])
            truth_manifest = truth_fasta = truth_sha = None
            if cohort == "synthetic":
                case = source_cases.get(alias)
                pinned = synthetic_truth.get(case.source_id) if case else None
                if pinned is None or case is None:
                    continue  # per-case truth pin absent: reject
                case_dir = case.r1.parent.parent
                truth_manifest = case_dir / "manifest.json"
                truth_fasta = case_dir / "hidden-truth" / "haplotypes.fasta"
                if (not truth_manifest.is_file()
                        or not truth_fasta.is_file()):
                    continue  # per-case truth artifact absent: reject
                manifest = json.loads(truth_manifest.read_bytes())
                truth_sha = manifest["sha256"].get(
                    "hidden-truth/haplotypes.fasta")
                if truth_sha != pinned or sha256_file(truth_fasta) != pinned:
                    continue  # truth binding drift: reject
            arms.append({
                "tool_id": REMAP_TOOL_ID, "cohort": cohort, "alias": alias,
                "input_sha256": {"R1": hashes["R1"], "R2": hashes["R2"]},
                "manifest_sha256": rr.input_manifest([pair]),
                "cohort_manifest_sha256": cohort_manifest,
                "source_commit": registry["source_commit"],
                "image_sha256": registry["image"]["sha256"],
                "image_digest": REMAP_UPSTREAM_MANIFEST_SHA256,
                "expected_source_commit":
                    registry["base_contract"]["upstream_source_commit"],
                # Private truth asset paths are deliberately NOT exported in
                # the public plan. The dispatcher resolves them from the
                # receipt-attested source case by source_id at run time.
                "source_id": case.source_id if cohort == "synthetic" else None,
                "truth_sha256": truth_sha})
    return arms, registry_sha


def remap_pending(root, arms):
    """All 662 runnable remap arms (198 physical + 464 synthetic) missing a
    bound terminal receipt. Both cohorts are scheduled continuously under the
    coordinator's bounded grant; ordinary PX backfills whenever remap defers.
    """
    return [arm for arm in arms if verify_remap_receipt(root, arm) is None]



def build_plan(registry, source, root, *, provenance_root=None):
    """Order physical before synthetic for every eligible assembler.

    ``provenance_root`` lets an isolated registry copy verify its own receipts
    instead of the deployed evidence root; it never changes queue ordering.
    """
    data, tools = _tool_rows(registry, provenance_root=provenance_root)
    case_hashes = source.validate(collect_hashes=True)
    arms, accepted_ids, pending = [], [], []
    # Founder order applies globally: every assembler finishes the 198 physical
    # cases before any assembler starts a 464-synthetic case.
    for cohort in COHORTS:
        for tool in tools:
            for case in source.cases(cohort):
                arm = {"tool_id": tool["id"], "cohort": cohort,
                       "alias": case.alias,
                       "input_sha256": case_hashes[(cohort, case.alias)],
                       **{key: tool[key] for key in (
                           "source_commit", "adapter_commit", "image_sha256")}}
                arms.append(arm)
                receipt = verify_receipt(root, arm)
                if (_receipt_accepted(receipt)
                        and not _authorized_retry_available(root, arm, receipt)):
                    accepted_ids.append(receipt_id(arm))
                else:
                    pending.append(arm)
    plan = {
        "schema": SCHEMA, "qualifying": False,
        "registry_sha256": sha256_file(registry),
        "frozen_seven_manifest_sha256": data["policy"]["frozen_seven_manifest_sha256"],
        "tools": [tool["id"] for tool in tools],
        "expected_counts": EXPECTED_COUNTS,
        "total_arms": len(arms), "accepted_arms": len(accepted_ids),
        "accepted_ids": accepted_ids,
        "arm_identities": [_arm_identity(arm) for arm in arms],
        "pending_arms": len(pending), "pending": pending,
    }
    remap_all, remap_registry_sha = remap_candidates(root, case_hashes, source)
    plan["remap_arms"] = remap_all
    plan["remap_all_ids"] = [receipt_id(arm) for arm in remap_all]
    plan["remap_pending"] = remap_pending(root, remap_all)
    plan["remap_registry_sha256"] = remap_registry_sha
    _assert_public(plan)
    return plan


def checkpoint_path(root):
    return Path(root) / "state" / "checkpoint.json"


def write_checkpoint(root, plan, completed):
    """Persist a verified snapshot; receipts remain the resume authority.

    Serialized with receipt/index transactions so checkpoint publication
    cannot race with canonical receipt or index mutation.
    """
    state = {"schema": CHECKPOINT_SCHEMA, "plan_sha256": _plan_digest(plan),
             "completed": list(completed)}
    _assert_public(state)
    with receipt_transaction(root, write=True):
        return _atomic_json(checkpoint_path(root), state)


def _receipt_accepted(receipt):
    return isinstance(receipt, dict) and not (
        receipt.get("outcome") == "failure"
        and receipt.get("failure_reason") in INFRASTRUCTURE_FAILURE_REASONS
        and receipt.get("attempt", 1) < MAX_INFRA_ATTEMPTS)


def _authorized_retry_available(root, arm, receipt):
    """An exhausted infrastructure arm stays pending only once authorized."""
    if (not isinstance(receipt, dict)
            or receipt.get("outcome") != "failure"
            or receipt.get("failure_reason")
            not in INFRASTRUCTURE_FAILURE_REASONS
            or receipt.get("attempt") != MAX_INFRA_ATTEMPTS):
        return False
    from . import px_retry_authorization as authz
    return authz.verify(root, arm) is not None


def resume(plan, root):
    """Reconcile a checkpoint with receipts; receipts remain authoritative."""
    path = checkpoint_path(root)
    if path.is_file():
        with receipt_transaction(root):
            raw = path.read_bytes() if path.is_file() else b""
        state = json.loads(raw) if raw else {}
        if (state.get("schema") == CHECKPOINT_SCHEMA
                and state.get("plan_sha256") == _plan_digest(plan)):
            completed = set(state.get("completed", []))
            known = set(plan.get("accepted_ids", [])) | {
                receipt_id(arm) for arm in plan["pending"]}
            known |= set(plan.get("remap_all_ids", []))
            if not completed <= known:
                raise ValueError("PX checkpoint claims an unknown arm")
        # A checkpoint from another plan is a stale hint. Receipts are the
        # resume authority, so ignore it rather than blocking a restart after
        # an eligibility change. Never rewrite or delete the preserved file.
    pending = remap_pending(root, plan.get("remap_arms", []))
    for arm in plan["pending"]:
        receipt = verify_receipt(root, arm)
        if (not _receipt_accepted(receipt)
                or _authorized_retry_available(root, arm, receipt)):
            pending.append(arm)
    return pending


def _arm_identity(arm):
    return {key: arm[key] for key in (
        "tool_id", "cohort", "alias", "source_commit", "adapter_commit",
        "image_sha256", "input_sha256")}


def _plan_digest(plan):
    """Hash exact stable arm identities so queue drift invalidates checkpoints."""
    stable = {key: plan[key] for key in (
        "schema", "qualifying", "registry_sha256",
        "frozen_seven_manifest_sha256", "tools", "expected_counts", "total_arms")}
    if "arm_identities" in plan:
        stable["arm_identities"] = plan["arm_identities"]
    return hashlib.sha256(_json_bytes(stable)).hexdigest()


def admit_arm(registry, baseline, root, reserve_bytes):
    """Validate arm admission; available-space gating removed (Intent 018)."""
    data = exploratory_policy.checked(registry)
    if isinstance(reserve_bytes, bool) or not isinstance(reserve_bytes, int) or reserve_bytes < 1:
        raise ValueError("PX arm reservation must be a positive integer")
    return exploratory_space.admit_reserve(data, baseline, root,
                                   baseline["image_store"], baseline["workspace"],
                                   reserve_bytes)


def posthoc_score(root, arm, scorer, expected_source_sha256, *,
                   output_dir=None, case=None):
    """Score only after the output is hashed; truth stays inside the scorer."""
    receipt = verify_receipt(root, arm)
    if receipt is None or receipt["outcome"] != "success":
        raise ValueError("only a terminal successful arm can be scored")
    if getattr(scorer, "source_sha256", None) != expected_source_sha256:
        raise ValueError("source-frozen scorer identity changed")
    kwargs = dict(alias=arm["alias"], cohort=arm["cohort"],
                  output_sha256=receipt["output_sha256"],
                  output_dir=output_dir, receipt=receipt, arm=arm, case=case)
    try:
        row = scorer.score(**kwargs)
    except TypeError:
        row = scorer.score(alias=arm["alias"], cohort=arm["cohort"],
                           output_sha256=receipt["output_sha256"])
    if (not isinstance(row, dict) or row.get("alias") != arm["alias"]
            or row.get("outcome") not in ("success", "failure")):
        raise ValueError("independent scorer returned an invalid row")
    # The comparable RAM metric comes from the immutable receipt, never from
    # the scorer; preserve null unless its sampler attests whole-container
    # scope with an explicit method and version.
    row.update(peak_ram_fields(receipt))
    row["peak_ram_observed_mib"] = peak_ram_observed_mib(receipt)
    _assert_public(row)
    return {"schema": RESULT_SCHEMA, "tool_id": arm["tool_id"],
            "source_commit": arm["source_commit"],
            "adapter_commit": arm["adapter_commit"],
            "image_sha256": arm["image_sha256"], "cohort": arm["cohort"],
            "expected_sample_count": EXPECTED_COUNTS[arm["cohort"]],
            "scorer_source_sha256": expected_source_sha256, "samples": [row]}


def write_results(root, arm, result):
    """Emit a publication-compatible, alias-only per-case results file."""
    _assert_public(result)
    path = Path(root) / "results" / (receipt_id(arm) + "-results.json")
    return path, _atomic_json(path, result)
