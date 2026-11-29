"""Resumable, reference-blind cohort planner for NONQUALIFYING PX explorers.

This module is deliberately inert: it builds a verified queue of per-case arms,
attests immutable receipts and exports only public aliases. It never launches a
MiCall process. Execution belongs to the PR411 guarded single-worker launcher
and is wired in by ``px_supervisor`` only after image-agent handoff.
"""
import csv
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
FAILURE_REASONS = frozenset((
    "error", "timeout", "no_contigs", "no_final_max", "disk_stop",
    "wall_limit", "observed_rss_limit", "measurement_unavailable",
    "identity_lost", "binding_unavailable",
))
# Infrastructure failures preserve attempts and may be retried boundedly.
INFRASTRUCTURE_FAILURE_REASONS = frozenset(
    ("disk_stop", "measurement_unavailable", "identity_lost",
     "binding_unavailable"))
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
    record.update(peak_ram_fields(receipt))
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
    if not tools:
        raise ValueError("no pilot/image-proof-certified PX assembler is eligible")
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


def arm_from_receipt(root, identifier):
    """Recover canonical arm identity from an indexed terminal receipt."""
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
    _assert_public(data)
    return data


def verify_receipt(root, arm):
    """Only a content-hashed, terminal, pin-bound receipt can end an arm."""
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
    """Write an immutable terminal receipt; preserve original infra failures.

    Sampler and timer attestations are read only from the runner's bound
    evidence, never from dispatch metadata or post-hoc side files.
    """
    existing = verify_receipt(root, arm)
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
    fields = peak_ram_fields(runner_attestation)
    if attested(fields):
        receipt.update(fields)
    clock = timing.timing_fields(runner_attestation)
    if clock and outcome != "success":
        raise ValueError("failed arm cannot claim runtime attestation")
    receipt.update(clock)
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
    _assert_public(plan)
    return plan


def checkpoint_path(root):
    return Path(root) / "state" / "checkpoint.json"


def write_checkpoint(root, plan, completed):
    """Persist a verified snapshot; receipts remain the resume authority."""
    state = {"schema": CHECKPOINT_SCHEMA, "plan_sha256": _plan_digest(plan),
             "completed": list(completed)}
    _assert_public(state)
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
        state = json.loads(path.read_bytes())
        if (state.get("schema") != CHECKPOINT_SCHEMA
                or state.get("plan_sha256") != _plan_digest(plan)):
            raise ValueError("PX checkpoint does not match its plan")
        completed = set(state.get("completed", []))
        known = set(plan.get("accepted_ids", [])) | {
            receipt_id(arm) for arm in plan["pending"]}
        if not completed <= known:
            raise ValueError("PX checkpoint claims an unknown arm")
    pending = []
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
