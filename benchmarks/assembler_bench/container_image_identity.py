"""Validate the public /bench/ actual container image ID inventory.

``image_sha256`` stays the receipt identity; the displayed value is the actual
image ID. Lookups are keyed by exact identity, not tool name: cohorts can reuse
one image ID and one tool can carry different identities across runs. Nothing
here queries a live store, service or registry, and no free-space condition is
introduced.
"""
import argparse
import copy
import hashlib
import json
import re
from pathlib import Path

SCHEMA = "ivanka.assembler-bench.container-image-ids.v1"
SOURCE_SCHEMA = "ivanka.container-image-id.inventory.v1"
HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SECRET = re.compile(r"/workspace/|/home/|\.fastq|patient[-_]?id", re.I)
RECEIPT_SCHEMA = "ivanka.exploratory.image.receipt.v1"
PREFLIGHT_SCHEMA = "ivanka.px.image-cutover-preflight.v1"
SOURCE = "https://github.com/ottojung/MiCall"
LOCAL_ID, REPO_DIGEST, ATTESTED = "local-id", "repo-digest", "attested-id"
METHODS = (LOCAL_ID, REPO_DIGEST, ATTESTED)
VERIFIED, BUILD_ONLY = "verified", "build-only"
MEASUREMENT_FIELDS = ("score", "seconds", "runtime", "outcome", "cohort",
                      "canonical_alias", "sample_count")


def is_hex(value, pattern=HEX64):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def resolve(identity, inventory):
    """Bind one exact identity in entries of ``(local_id, repo_digests)``."""
    if not is_hex(identity):
        return None
    manifest = "sha256:" + identity
    ids = {image_id for image_id, digests in inventory if is_hex(image_id)
           and (image_id == identity or
                any(value == manifest or value.endswith("@" + manifest)
                    for value in digests))}
    if len(ids) == 1:
        found = ids.pop()
        return (LOCAL_ID if found == identity else REPO_DIGEST, found)
    return None  # absent, ambiguous or unverified: never guess an ID


def verify_image_receipt(path, *, evidence_sha256, tool, identity,
                         source_commit, adapter_commit):
    """Verify one standalone OCI build receipt without touching live state."""
    try:
        blob = Path(path).read_bytes()
    except OSError:
        return False
    if hashlib.sha256(blob).hexdigest() != evidence_sha256:
        return False
    try:
        data = json.loads(blob)
    except (ValueError, TypeError):
        return False
    return (data.get("schema") == RECEIPT_SCHEMA
            and data.get("tool_id") == tool
            and data.get("image_sha256") == identity
            and data.get("source_commit") == source_commit
            and data.get("adapter_commit") == adapter_commit
            and data.get("pilot") is False
            and data.get("benchmark") is False
            and is_hex(data.get("native_binary_sha256")))


def check(document):
    """Verify known mappings; unknown receipts are honestly left unrecorded."""
    if document.get("schema") != SCHEMA:
        raise ValueError("unsupported container image identity schema")
    if SECRET.search(json.dumps(document)):
        raise ValueError("private path in public image identities")
    source = document.get("source")
    if (not isinstance(source, dict) or source.get("schema") != SOURCE_SCHEMA
            or source.get("kind") != "pinned-podman-store-inventory"
            or not is_hex(source.get("inventory_sha256"))
            or not isinstance(source.get("images"), dict)
            or not source["images"]):
        raise ValueError("invalid pinned store inventory")
    pairs = []
    by_bound = {}
    for tool, item in source["images"].items():
        if (not isinstance(item, dict) or not is_hex(item.get("bound"))
                or not is_hex(item.get("container_image_id"))):
            raise ValueError("unverified pinned inventory entry: " + str(tool))
        bound, image_id = item["bound"], item["container_image_id"]
        if bound in by_bound and by_bound[bound] != image_id:
            raise ValueError("ambiguous pinned digest binding: " + bound)
        by_bound[bound] = image_id
        pairs.append((image_id, {"sha256:" + bound}))

    identities = document.get("identities")
    if not isinstance(identities, dict) or not identities:
        raise ValueError("missing public image identities")
    for key, record in identities.items():
        if (not is_hex(key) or not isinstance(record, dict)
                or record.get("status") != VERIFIED
                or not is_hex(record.get("container_image_id"))
                or record.get("method") not in METHODS
                or not isinstance(record.get("evidence"), str)):
            raise ValueError("invalid published identity: " + str(key))
        method, image_id = record["method"], record["container_image_id"]
        if method == ATTESTED:
            if image_id != key:
                raise ValueError("attested ID is not the receipt itself: " + key)
        elif (by_bound.get(key) != image_id
              or resolve(key, pairs) != (method, image_id)):
            raise ValueError("actual ID differs from source-bound lookup: " + key)
    # A newly published receipt has no actual-ID evidence yet. It stays
    # "Not recorded" in the table; it must never block valid measurements or
    # cause an ID to be inferred from a digest or another tool's image.
    builds = document.get("builds")
    if not isinstance(builds, dict):
        raise ValueError("missing build inventory")
    for tool, item in builds.items():
        if (not isinstance(item, dict) or item.get("status") != BUILD_ONLY
                or any(key in item for key in MEASUREMENT_FIELDS)
                or not is_hex(item.get("evidence_sha256"))
                or not is_hex(item.get("source_commit"), HEX40)
                or not is_hex(item.get("adapter_commit"), HEX40)
                or (item.get("source_branch") is not None and
                    (not isinstance(item["source_branch"], str) or
                     not item["source_branch"].startswith("bench/")))
                or item.get("source_url") != SOURCE + "/tree/" + item[
                    "adapter_commit"]):
            raise ValueError("invalid standalone build entry: " + str(tool))
        identity = item.get("image_sha256")
        bound = identities.get(identity)
        if (not is_hex(identity) or not bound
                or bound["container_image_id"] != item.get("container_image_id")):
            raise ValueError("build-only record needs a real OCI receipt: " + tool)
    return len(identities)


def refresh(document, *, preflight, inventory_sha256, registry, receipts,
            measured=()):
    """Merge source-proven actual IDs for newly built images.

    ``preflight`` is a read-only pinned-store inventory binding each exact
    receipt digest to one local image ID. ``registry`` supplies candidates
    whose image receipts are verified under ``receipts``. Only the identity
    asset is changed: scores, cases and cohort provenance are never touched.
    """
    from .exploratory_policy import verified_receipt

    if document.get("schema") != SCHEMA:
        raise ValueError("unsupported container image identity schema")
    if (not isinstance(preflight, dict)
            or preflight.get("schema") != PREFLIGHT_SCHEMA
            or preflight.get("ok") is not True
            or not is_hex(inventory_sha256)
            or not isinstance(preflight.get("images"), dict)
            or not preflight["images"]):
        raise ValueError("read-only image inventory is not verified")
    storage = preflight.get("storage")
    if storage is not None and (
            not isinstance(storage, dict)
            or any(not isinstance(storage.get(key), str) or not storage[key]
                   for key in ("driver", "graphroot", "runroot"))):
        raise ValueError("invalid pinned store inventory storage")
    candidates = {item["id"]: item for item in registry.get("candidates", [])}
    branches = registry.get("adapter_branch_commits", {})
    if not isinstance(branches, dict):
        raise ValueError("invalid registry adapter pins")
    result = copy.deepcopy(document)
    seen, measured_tools = {}, set(measured)
    for tool, item in preflight["images"].items():
        if (not isinstance(item, dict) or not is_hex(item.get("bound"))
                or not is_hex(item.get("local_id"))):
            raise ValueError("unverified source inventory entry: " + str(tool))
        bound, local_id = item["bound"], item["local_id"]
        if tool in measured_tools:
            result["builds"].pop(tool, None)
        if bound in seen and seen[bound] != local_id:
            raise ValueError("ambiguous source digest binding: " + bound)
        seen[bound] = local_id
        candidate = candidates.get(tool)
        if (candidate is None or candidate.get("image_sha256") != bound
                or candidate.get("status") not in ("image-pinned", "pilot",
                                                   "benchmarked")):
            raise ValueError("registry identity differs from source inventory: " + tool)
        adapter = branches.get(tool)
        declared = candidate.get("adapter_commit")
        if adapter and declared and adapter != declared:
            raise ValueError("conflicting registry adapter pins: " + tool)
        adapter = adapter or declared
        if not is_hex(adapter, HEX40):
            raise ValueError("missing registry adapter pin: " + tool)
        evidence = candidate.get("image_evidence") or {}
        bound_candidate = dict(candidate, adapter_commit=adapter)
        if not verified_receipt(bound_candidate, evidence, "image",
                                provenance_root=receipts):
            raise ValueError("no verified image receipt: " + tool)
        method = LOCAL_ID if bound == local_id else REPO_DIGEST
        source_images = result["source"]["images"]
        old_source = source_images.get(tool)
        if old_source and old_source.get("bound") != bound:
            # Keep the historical measured digest under its own key; the new
            # verified ID is added without relabelling earlier rows.
            source_images[tool + "@" + bound] = {
                "bound": bound, "container_image_id": local_id}
        elif old_source and old_source.get("container_image_id") != local_id:
            raise ValueError("source inventory drifts from preserved evidence: " + tool)
        else:
            source_images[tool] = {"bound": bound,
                                   "container_image_id": local_id}
        previous = result["identities"].get(bound)
        if previous:
            if previous.get("container_image_id") != local_id:
                raise ValueError("new evidence conflicts with preserved ID: " + bound)
            # The same actual ID may already be published with another proof
            # method. Keep that historical evidence verbatim; only this tool's
            # build provenance is added below.
        else:
            result["identities"][bound] = {
                "container_image_id": local_id, "status": VERIFIED,
                "method": method, "evidence": inventory_sha256}
        if tool in measured_tools:
            # Branch metadata is only needed for a build-only record. The
            # verified receipt above already binds this actual ID.
            continue
        receipt = json.loads(Path(evidence["path"]).read_bytes())
        branch = receipt.get("adapter_branch")
        if branch is not None and (not isinstance(branch, str)
                                   or not branch.startswith("bench/")):
            raise ValueError("unverified adapter provenance: " + tool)
        result["builds"][tool] = {
            "status": BUILD_ONLY, "image_sha256": bound,
            "container_image_id": local_id,
            "source_commit": candidate["source_commit"],
            "adapter_commit": adapter, "source_url": SOURCE + "/tree/" + adapter,
            "source_branch": branch, "receipt_name": Path(evidence["path"]).name,
            "evidence_sha256": evidence["sha256"]}
    result["source"]["inventory_sha256"] = inventory_sha256
    check(result)
    return result


def validate(site):
    site = Path(site)
    document = json.loads((site / "data/container-image-ids.json").read_text())
    return check(document)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path)
    parser.add_argument("--preflight", type=Path)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--receipts", type=Path)
    parser.add_argument("--measured", nargs="*", default=())
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.preflight:
        if not all((args.site, args.registry, args.receipts, args.output)):
            parser.error("refresh needs --site --registry --receipts --output")
        current = json.loads(
            (args.site / "data/container-image-ids.json").read_text())
        raw = args.preflight.read_bytes()
        preflight = json.loads(raw)
        registry = json.loads(args.registry.read_bytes())
        updated = refresh(current, preflight=preflight,
                          inventory_sha256=hashlib.sha256(raw).hexdigest(),
                          registry=registry, receipts=args.receipts,
                          measured=args.measured)
        args.output.write_text(json.dumps(updated, sort_keys=True,
                                          separators=(",", ":")) + "\n")
        print("CONTAINER_IMAGE_IDS_REFRESHED", len(updated["identities"]))
    else:
        if not args.site:
            parser.error("--site is required")
        print("CONTAINER_IMAGE_IDS_VERIFIED", validate(args.site))


if __name__ == "__main__":
    main()
