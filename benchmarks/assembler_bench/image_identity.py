"""Generic local OCI image identity evidence for public container IDs.

A registry or receipt may legitimately carry either a local image ID or an
 immutable manifest digest in its ``image_sha256`` field. The public site's
 "Container image ID" column must show the *actual inspected local OCI ID*,
never a digest guessed from that field. This module derives and validates one
generic evidence object from the exact bytes of ``podman image inspect``; it
has no assembler-specific cases and never rewrites a registry or receipt.
"""
import hashlib
import json
import re

SCHEMA = "ivanka.assembler-bench.container-image.v1"
SHA64 = re.compile(r"^[0-9a-f]{64}$")
DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")


def _canonical(value):
    """Accept a bare digest, sha256:... or an image@sha256:... repo reference."""
    if not isinstance(value, str):
        return None
    if "@" in value:
        value = value.rsplit("@", 1)[1]
    match = DIGEST.fullmatch(value)
    if match:
        return match.group(1)
    return value if SHA64.fullmatch(value) else None


def container_image_identity(inspect_bytes, *, expected_image_sha256=None):
    """Bind one local image ID to its exact manifest/RepoDigest and bytes.

    ``inspect_bytes`` must be the unmodified output of ``podman image inspect``
    for exactly one image. A ``RepoDigest`` is required: a local ID alone does
    not prove which immutable manifest was pulled. ``expected_image_sha256`` is
    checked against BOTH identities so a mixed ID/digest registry remains valid
    without a special case; it is never used to invent an identity.
    """
    if isinstance(inspect_bytes, str):
        inspect_bytes = inspect_bytes.encode()
    raw = bytes(inspect_bytes)
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise ValueError("image inspect is not valid JSON") from exc
    records = payload if isinstance(payload, list) else [payload]
    if len(records) != 1 or not isinstance(records[0], dict):
        raise ValueError("image inspect must describe exactly one image")
    record = records[0]
    image_id = _canonical(record.get("Id"))
    if image_id is None:
        raise ValueError("image inspect lacks an exact local image ID")
    repo_digests = record.get("RepoDigests")
    if (not isinstance(repo_digests, list)
            or any(_canonical(item) is None for item in repo_digests)
            or not repo_digests):
        raise ValueError("image inspect lacks an exact RepoDigest")
    inspected_digest = _canonical(record.get("Digest"))
    digests = []
    for value in repo_digests:
        digest = _canonical(value)
        if digest not in digests:
            digests.append(digest)
    if inspected_digest is not None and inspected_digest not in digests:
        raise ValueError("inspected digest is not bound to any RepoDigest")
    if inspected_digest is None:
        if len(digests) != 1:
            raise ValueError("ambiguous RepoDigest without inspected digest")
        inspected_digest = digests[0]
    expected = _canonical(expected_image_sha256)
    if expected is None and expected_image_sha256 is not None:
        raise ValueError("expected image identity is not a sha256 value")
    if expected is not None and expected not in (image_id, inspected_digest):
        raise ValueError("expected image identity is neither local ID nor digest")
    return {
        "schema": SCHEMA,
        "image_id": image_id,
        "manifest_digest": inspected_digest,
        "repo_digests": ["sha256:" + item for item in digests],
        "inspect_sha256": hashlib.sha256(raw).hexdigest(),
        "method": "podman-image-inspect",
    }


def validate_container_image_identity(value):
    """Validate a published container-image evidence object, fail closed."""
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise ValueError("unsupported container image evidence schema")
    image_id = _canonical(value.get("image_id"))
    digest = _canonical(value.get("manifest_digest"))
    inspect = _canonical(value.get("inspect_sha256"))
    if (image_id is None or digest is None or inspect is None
            or value.get("method") != "podman-image-inspect"):
        raise ValueError("container image evidence lacks exact identity binding")
    repo = value.get("repo_digests")
    if (not isinstance(repo, list) or not repo
            or any(_canonical(item) != digest for item in repo)):
        raise ValueError("container image RepoDigest drift")
    return value
