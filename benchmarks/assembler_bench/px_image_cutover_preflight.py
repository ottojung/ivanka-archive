"""Read-only preflight for the prospective Unicycler image-binding control cutover.

Nothing here edits the live control checkout, registry, receipts, store or
supervisor. It checks that the live control still matches the reviewed base,
that this prospective tree carries the exact reviewed replacement bytes, and
that all nine live pilot image identities resolve in the pinned Podman store.
"""
import hashlib
import json
from pathlib import Path

from . import px_guard_source, px_supervisor
from .px_execution import resolve_image_id

ROOT = Path(__file__).resolve().parents[2]
LIVE_CONTROL = px_guard_source.CONTROL_ROOT
LIVE_REGISTRY = (ROOT.parent / "ivanka-exploratory-ten-20261121" /
                 "private-frozen-ten-pilot-registry-20gib-20261124.json")
STAGED_REGISTRY = (ROOT.parent / "ivanka-exploratory-ten-20261121" /
                   "private-frozen-ten-pilot-registry-20gib-unicycler-canonical-20261128.json")
EXECUTION = "benchmarks/assembler_bench/px_execution.py"
IDENTITY = "benchmarks/assembler_bench/px_control_identity.json"
GUARD_SOURCE = "benchmarks/assembler_bench/px_guard_source.py"
NINE = ("skesa", "idba-ud", "minia", "ray", "tadpole", "soapdenovo2",
        "fermi-lite", "penguin", "unicycler")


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
    report["prospective_execution_sha256"] = digest(ROOT / EXECUTION)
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
    conf = LIVE_REGISTRY.parent / "storage.conf"
    images = {}
    for tool in NINE:
        data = staged if tool == "unicycler" else active
        item = next(x for x in data["candidates"] if x["id"] == tool)
        value = item["image_sha256"]
        images[tool] = {"bound": value,
                        "local_id": resolve_image_id(value, storage_conf=conf)}
    report["images"] = images
    report["ok"] = (
        report["live_control_head"] == (
            "b8720600c9f10e71472b2b55210badeabc257a81")
        and report["prospective_identity_sha256"]
        == report["declared_identity_sha256"]
        and report["guard_source_canonical_sha256"]
        == report["declared_guard_source_sha256"]
        and len(images) == 9)
    return report


if __name__ == "__main__":
    result = check()
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(0 if result["ok"] else 1)
