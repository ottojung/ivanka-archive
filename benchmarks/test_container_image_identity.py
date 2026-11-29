"""Generic local OCI ID / manifest digest publication evidence (no assembler special cases)."""
import json
import unittest
from pathlib import Path

from assembler_bench.image_identity import (
    SCHEMA as CONTAINER_IMAGE_SCHEMA, container_image_identity,
    validate_container_image_identity)
from assembler_bench.public_validation import check_evidence
from assembler_bench.public_view import merge_evidence

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "site/bench/app.js"

IMAGE_ID = "bec004a8d0e134a06c39d45ee17d38dd53d1e536783ae61e80242143501c2a9a"
DIGEST = "7eded2788631859bb0fbe6b6f84f3d28e12d0546e0b11dd5a019b72e1ec4c411"
LOCAL_ID = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"


def inspect_bytes(*, image_id=IMAGE_ID, digest=DIGEST,
                  repo="ghcr.io/cfe-lab/micall@sha256:" + DIGEST):
    return json.dumps([{"Id": "sha256:" + image_id,
                        "Digest": "sha256:" + digest,
                        "RepoDigests": [repo]}], sort_keys=True).encode()


class ContainerImageIdentityTests(unittest.TestCase):
    def test_exact_inspect_and_repo_digest_binding(self):
        raw = inspect_bytes()
        item = container_image_identity(raw)
        self.assertEqual(item["schema"], CONTAINER_IMAGE_SCHEMA)
        self.assertEqual(item["image_id"], IMAGE_ID)
        self.assertEqual(item["manifest_digest"], DIGEST)
        self.assertEqual(item["repo_digests"], ["sha256:" + DIGEST])
        self.assertEqual(item["inspect_sha256"],
                         __import__("hashlib").sha256(raw).hexdigest())
        self.assertEqual(validate_container_image_identity(item), item)

    def test_expected_identity_accepts_both_bare_and_prefixed_forms(self):
        raw = inspect_bytes()
        for expected in (DIGEST, "sha256:" + DIGEST, IMAGE_ID,
                         "sha256:" + IMAGE_ID):
            with self.subTest(expected=expected):
                item = container_image_identity(raw,
                                                expected_image_sha256=expected)
                self.assertEqual(item["image_id"], IMAGE_ID)
        with self.assertRaisesRegex(ValueError, "neither local ID nor digest"):
            container_image_identity(raw, expected_image_sha256="f" * 64)

    def test_repo_digest_or_ambiguous_identity_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "RepoDigest"):
            container_image_identity(inspect_bytes(repo="ghcr.io/cfe-lab/micall"))
        raw = inspect_bytes()
        payload = json.loads(raw)
        payload[0]["Digest"] = "sha256:" + "a" * 64
        with self.assertRaisesRegex(ValueError, "not bound"):
            container_image_identity(json.dumps(payload).encode())


class MixedIdentityPublicationTests(unittest.TestCase):
    def _evidence(self):
        inspected = container_image_identity(inspect_bytes())
        local = container_image_identity(
            inspect_bytes(image_id=LOCAL_ID, digest="b" * 64,
                          repo="example/local@sha256:" + "b" * 64))
        path = ROOT / "site/bench/data/assembler-evidence.json"
        evidence = json.loads(path.read_text())
        by_id = {item["id"]: item for item in evidence["assemblers"]}
        by_id["unicycler"]["image_sha256"] = DIGEST
        by_id["unicycler"]["container_image"] = inspected
        by_id["skesa"]["image_sha256"] = LOCAL_ID
        by_id["skesa"]["container_image"] = local
        return evidence

    def test_both_registry_id_kinds_publish_the_inspected_local_id(self):
        evidence = self._evidence()
        self.assertGreater(check_evidence(evidence), 0)
        report = json.loads(
            (ROOT / "site/bench/data/runs.json").read_text())
        merged, joined = merge_evidence(report, evidence)
        roster = {item["id"]: item for item in merged["runs"][0]["roster"]}
        self.assertEqual(roster["unicycler"]["provenance"]["image_sha256"],
                         DIGEST)
        self.assertEqual(roster["unicycler"]["provenance"]["container_image"][
                             "image_id"], IMAGE_ID)
        self.assertEqual(roster["skesa"]["provenance"]["image_sha256"],
                         LOCAL_ID)
        self.assertEqual(roster["skesa"]["provenance"]["container_image"][
                             "image_id"], LOCAL_ID)

    def test_unbound_container_identity_is_rejected(self):
        evidence = self._evidence()
        unicycler = next(item for item in evidence["assemblers"]
                         if item["id"] == "unicycler")
        unicycler["image_sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "not bound to source evidence"):
            check_evidence(evidence)

    def test_site_column_uses_generic_container_id_evidence(self):
        text = APP.read_text()
        self.assertIn("Container image ID", text)
        self.assertIn("container.image_id", text)
        self.assertNotIn("Immutable image ID", text)


if __name__ == "__main__":
    unittest.main()
