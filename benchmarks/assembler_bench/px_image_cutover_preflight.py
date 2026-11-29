"""Read-only preflight for the prospective Unicycler image-binding control cutover.

Nothing here edits the live control checkout, registry, receipts, store or
supervisor. It checks that the live control still matches the reviewed base,
that this prospective tree carries the exact reviewed replacement bytes, and
that all nine live pilot image identities resolve in the pinned Podman store.
"""
import configparser
import hashlib
import json
from pathlib import Path

from . import px_cohort_scheduler as sched, px_guard_source, px_supervisor
from . import px_image_cutover as cutover
from .px_execution import load_cohort, resolve_image_id

ROOT = Path(__file__).resolve().parents[2]
LIVE_CONTROL = px_guard_source.CONTROL_ROOT
LIVE_REGISTRY = (ROOT.parent / "ivanka-exploratory-ten-20261121" /
                 "private-frozen-ten-pilot-registry-20gib-20261124.json")
STAGED_REGISTRY = (ROOT.parent / "ivanka-exploratory-ten-20261121" /
                   "private-frozen-ten-pilot-registry-20gib-unicycler-canonical-20261128.json")
EXECUTION = "benchmarks/assembler_bench/px_execution.py"
IDENTITY = "benchmarks/assembler_bench/px_control_identity.json"
GUARD_SOURCE = "benchmarks/assembler_bench/px_guard_source.py"
SUPERVISOR = "benchmarks/assembler_bench/px_supervisor.py"
NINE = ("skesa", "idba-ud", "minia", "ray", "tadpole", "soapdenovo2",
        "fermi-lite", "penguin", "unicycler")
BASE_HEAD = "b8720600c9f10e71472b2b55210badeabc257a81"
OLD_EXECUTION = "aafaa2f1f68709d83226f5f0f9c02c36e13e038938289917e62925ff25c54d58"
OLD_IDENTITY = "8891c6520f9aaa652ce0f9bde800513333ebdc0f57f4986777ad9fc4189d0286"
OLD_GUARD_SOURCE = (
    "073760e54137acd6cbbe913c4a6cfa8ad2c59d12285ca9380023a7deec670d69")
OLD_SUPERVISOR = (
    "8300d37b626e8618bc82c0fce249744d8f49048bb337a269c66447b9d3af961a")
EXPECTED_GRAPHROOT = "/workspace/ivanka-exploratory-podman-20261121/store"
EXPECTED_RUNROOT = "/workspace/ivanka-exploratory-podman-20261121/run"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def live_control_head():
    head = (LIVE_CONTROL / ".git" / "HEAD").read_text().strip()
    ref = head.split("ref: ", 1)[-1] if head.startswith("ref: ") else head
    if ref != head:
        ref = (LIVE_CONTROL / ".git" / ref).read_text().strip()
    return ref


def check():
    report = {"schema": "ivanka.px.image-cutover-preflight.v1"}
    report["live_control_head"] = live_control_head()
    report["live_control_execution_sha256"] = digest(LIVE_CONTROL / EXECUTION)
    report["base_execution_sha256"] = OLD_EXECUTION
    report["live_control_identity_sha256"] = digest(LIVE_CONTROL / IDENTITY)
    report["base_identity_sha256"] = OLD_IDENTITY
    report["live_control_guard_source_sha256"] = digest(
        LIVE_CONTROL / GUARD_SOURCE)
    report["base_guard_source_sha256"] = OLD_GUARD_SOURCE
    report["live_control_supervisor_sha256"] = digest(LIVE_CONTROL / SUPERVISOR)
    report["base_supervisor_sha256"] = OLD_SUPERVISOR
    prospective_execution = digest(ROOT / EXECUTION)
    report["prospective_execution_sha256"] = prospective_execution
    prospective_supervisor = digest(ROOT / SUPERVISOR)
    report["prospective_supervisor_sha256"] = prospective_supervisor
    identity = json.loads((ROOT / IDENTITY).read_text())
    report["manifest_execution_sha256"] = identity["sources"][EXECUTION]
    report["manifest_supervisor_sha256"] = identity["sources"][SUPERVISOR]
    conf = configparser.ConfigParser()
    if not conf.read(LIVE_REGISTRY.parent / "storage.conf"):
        raise ValueError("pinned Podman storage config unreadable")
    section = {key: value.strip("\"'") for key, value in conf["storage"].items()}
    report["storage"] = section
    report["prospective_identity_sha256"] = digest(ROOT / IDENTITY)
    report["declared_identity_sha256"] = px_guard_source.CONTROL_IDENTITY_SHA256
    guard = (ROOT / GUARD_SOURCE).read_text()
    canonical = __import__("re").sub(
        r'CONTROL_GUARD_SOURCE_SHA256 = "[a-f0-9]{64}"',
        'CONTROL_GUARD_SOURCE_SHA256 = "' + "0" * 64 + '"',
        guard, count=1)
    report["guard_source_canonical_sha256"] = hashlib.sha256(
        canonical.encode()).hexdigest()
    report["declared_guard_source_sha256"] = (
        px_guard_source.CONTROL_GUARD_SOURCE_SHA256)
    report["image_agent"] = px_supervisor.IMAGE_AGENT
    active = json.loads(LIVE_REGISTRY.read_text())
    staged = json.loads(STAGED_REGISTRY.read_text())
    report["registry_promotion"] = cutover.registry_promotion_plan(
        LIVE_REGISTRY, STAGED_REGISTRY)
    promoted_plan = sched.build_plan(
        STAGED_REGISTRY, load_cohort(), LIVE_REGISTRY.parent)
    report["promoted_plan_sha256"] = sched._plan_digest(promoted_plan)
    checkpoint = sched.checkpoint_path(LIVE_REGISTRY.parent)
    old_state = json.loads(checkpoint.read_bytes())
    known = set(promoted_plan.get("accepted_ids", [])) | {
        sched.receipt_id(arm) for arm in promoted_plan["pending"]}
    report["checkpoint"] = {
        "old_plan_sha256": old_state["plan_sha256"],
        "matches_active_registry_plan": cutover.checkpoint_matches_registry(
            LIVE_REGISTRY.parent, LIVE_REGISTRY, load_cohort()),
        "completed": old_state["completed"],
        "completed_count": len(old_state["completed"]),
        "promoted_pending_count": len(promoted_plan["pending"]),
        "promoted_accepted_count": len(promoted_plan.get("accepted_ids", [])),
        "all_completed_known": set(old_state["completed"]) <= known}
    storage_conf_path = LIVE_REGISTRY.parent / "storage.conf"
    images = {}
    for tool in NINE:
        data = staged if tool == "unicycler" else active
        item = next(x for x in data["candidates"] if x["id"] == tool)
        value = item["image_sha256"]
        images[tool] = {"bound": value,
                        "local_id": resolve_image_id(
                            value, storage_conf=storage_conf_path)}
    report["images"] = images
    report["ok"] = (
        report["live_control_head"] == BASE_HEAD
        and report["live_control_execution_sha256"] == OLD_EXECUTION
        and report["live_control_identity_sha256"] == OLD_IDENTITY
        and report["live_control_guard_source_sha256"] == OLD_GUARD_SOURCE
        and report["live_control_supervisor_sha256"] == OLD_SUPERVISOR
        and prospective_execution == report["manifest_execution_sha256"]
        and prospective_supervisor == report["manifest_supervisor_sha256"]
        and report["prospective_identity_sha256"]
        == report["declared_identity_sha256"]
        and report["guard_source_canonical_sha256"]
        == report["declared_guard_source_sha256"]
        and section.get("driver") == "overlay"
        and section.get("graphroot") == EXPECTED_GRAPHROOT
        and section.get("runroot") == EXPECTED_RUNROOT
        and report["registry_promotion"]["staged_sha256"] == (
            "4fefa3a692587ec58e37dac56345cdef7bb18d225ea5be33474579de21d81c31")
        and report["checkpoint"]["matches_active_registry_plan"]
        and report["checkpoint"]["all_completed_known"]
        and len(images) == 9)
    return report


if __name__ == "__main__":
    result = check()
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(0 if result["ok"] else 1)
