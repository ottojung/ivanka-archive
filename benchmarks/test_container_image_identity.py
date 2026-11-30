"""Exact actual image IDs: mixed identities, ambiguity and honest build evidence."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from assembler_bench import container_image_identity as ident
from assembler_bench.site_build import SITE, build
from assembler_bench.public_vocabulary import assert_clean

FIXTURE = Path(__file__).resolve().parent / "fixtures/container_image_ids"
LEGACY, MANIFEST, LOCAL, UNKNOWN = "b" * 64, "c" * 64, "d" * 64, "e" * 64
SOURCE, ADAPTER = "1" * 40, "2" * 40
RECEIPT = "image-example.receipt.json"
RECEIPT_SHA = hashlib.sha256((FIXTURE / RECEIPT).read_bytes()).hexdigest()


def document():
    return {
        "schema": ident.SCHEMA,
        "source": {"schema": ident.SOURCE_SCHEMA,
                   "kind": "pinned-podman-store-inventory",
                   "inventory_sha256": "f" * 64,
                   "images": {
                       "legacy": {"bound": LEGACY, "container_image_id": LEGACY},
                       "example": {"bound": MANIFEST, "container_image_id": LOCAL}}},
        "identities": {
            LEGACY: {"container_image_id": LEGACY, "status": "verified",
                     "method": ident.LOCAL_ID, "evidence": "pinned-store"},
            MANIFEST: {"container_image_id": LOCAL, "status": "verified",
                       "method": ident.REPO_DIGEST, "evidence": "pinned-store"}},
        "builds": {}}


def runs():
    return [{"tools": ["legacy", "example", "unmapped"],
             "images": {"legacy": LEGACY, "example": MANIFEST,
                        "unmapped": None},
             "roster": [], "micall_fork_provenance": {}}]


def build_evidence(root, *, tool="fresh", bound=UNKNOWN, local_id=LOCAL):
    """Write a genuine receipt, registry candidate and read-only ID inventory."""
    receipts = Path(root) / "receipts"
    receipts.mkdir(parents=True, exist_ok=True)
    path = receipts / ("image-" + tool + ".json")
    path.write_text(json.dumps({
        "schema": ident.RECEIPT_SCHEMA, "tool_id": tool,
        "image_sha256": bound, "source_commit": SOURCE,
        "adapter_commit": ADAPTER, "adapter_branch": "bench/assembler-" + tool,
        "native_binary_sha256": "a" * 64, "pilot": False,
        "benchmark": False, "qualifying": False}))
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    # Real registries leave candidate.adapter_commit null and pin the adapter
    # only in adapter_branch_commits.
    registry = {"schema": "ivanka.exploratory.assemblers.v1", "candidates": [{
        "id": tool, "status": "image-pinned", "image_sha256": bound,
        "source_commit": SOURCE, "adapter_commit": None,
        "image_evidence": {"path": str(path), "sha256": sha}}],
        "adapter_branch_commits": {tool: ADAPTER}}
    preflight = {"schema": ident.PREFLIGHT_SCHEMA, "ok": True,
                 "storage": {"driver": "overlay", "graphroot": "/store/root",
                             "runroot": "/store/run"},
                 "images": {tool: {"bound": bound, "local_id": local_id}}}
    source = Path(root) / "preflight.json"
    source.write_text(json.dumps(preflight, sort_keys=True))
    return receipts, registry, preflight, hashlib.sha256(
        source.read_bytes()).hexdigest(), path


class ContainerImageIdentityTests(unittest.TestCase):
    def test_mixed_ids_shared_image_and_ambiguity(self):
        doc = document()
        self.assertEqual(ident.check(doc), 2)
        digests = {"sha256:" + MANIFEST}
        self.assertEqual(ident.resolve(MANIFEST, [(LOCAL, digests | {
            "localhost/example@sha256:" + MANIFEST})]),
            (ident.REPO_DIGEST, LOCAL))
        self.assertIsNone(ident.resolve(MANIFEST, [(LEGACY, digests),
                                                   (LOCAL, digests)]))
        self.assertIsNone(ident.resolve(None, []))
        self.assertIsNone(ident.resolve(UNKNOWN, [(LEGACY, set())]))

    def test_no_case_rewrites_or_repointed_identity(self):
        doc = document()
        doc["identities"][MANIFEST.upper()] = doc["identities"].pop(MANIFEST)
        with self.assertRaises(ValueError):
            ident.check(doc)
        doc = document()
        doc["identities"][MANIFEST]["container_image_id"] = LEGACY
        with self.assertRaises(ValueError):
            ident.check(doc)

    def test_new_run_identity_is_not_blocking_and_not_guessed(self):
        doc = document()
        self.assertEqual(ident.check(doc), 2)
        self.assertIsNone(ident.resolve(UNKNOWN,
            [(item["container_image_id"], set())
             for item in doc["source"]["images"].values()]))
        self.assertNotIn(UNKNOWN, doc["identities"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bench"
            shutil.copytree(SITE, root)
            report = json.loads((root / "data/runs.json").read_text())
            fresh = json.loads(json.dumps(report["runs"][0]))
            fresh["id"] = "new-receipt-run"
            fresh["images"]["savage-denovo"] = UNKNOWN
            report["runs"].append(fresh)
            (root / "data/runs.json").write_text(json.dumps(report))
            self.assertEqual(ident.validate(root), 31)
            build(Path(tmp) / "_site", root)
        # A publisher refresh on real evidence can add the known mapping.
        doc["identities"][UNKNOWN] = {
            "container_image_id": UNKNOWN, "status": "verified",
            "method": ident.ATTESTED, "evidence": "source-proven-receipt"}
        self.assertEqual(ident.check(doc), 3)

    def test_identity_resolution_is_per_run_not_per_tool(self):
        doc = document()
        historic = MANIFEST.replace("c", "a", 1)
        doc["identities"][historic] = {
            "container_image_id": historic, "status": "verified",
            "method": ident.ATTESTED, "evidence": "attestation-digest"}
        self.assertEqual(ident.check(doc), 3)
        self.assertEqual(doc["identities"][MANIFEST]["container_image_id"], LOCAL)
        self.assertEqual(doc["identities"][historic]["container_image_id"], historic)

    def test_build_record_requires_authentic_oci_receipt(self):
        doc = document()
        self.assertTrue(ident.verify_image_receipt(
            FIXTURE / RECEIPT, evidence_sha256=RECEIPT_SHA, tool="example",
            identity=MANIFEST, source_commit=SOURCE, adapter_commit=ADAPTER))
        doc["builds"]["example"] = {
            "status": ident.BUILD_ONLY, "evidence_sha256": RECEIPT_SHA,
            "source_commit": SOURCE, "adapter_commit": ADAPTER,
            "source_url": ident.SOURCE + "/tree/" + ADAPTER,
            "receipt_name": RECEIPT,
            "image_sha256": MANIFEST, "container_image_id": LOCAL}
        self.assertEqual(ident.check(doc), 2)
        # A source-pinned staged tool is not a build and gets no record.
        staged = json.loads(json.dumps(doc))
        staged["builds"]["source-pinned"] = {
            "status": ident.BUILD_ONLY, "evidence_sha256": "a" * 64,
            "source_commit": SOURCE, "adapter_commit": ADAPTER,
            "source_url": ident.SOURCE + "/tree/" + ADAPTER,
            "image_sha256": None, "container_image_id": None}
        with self.assertRaises(ValueError):
            ident.check(staged)
        measured = json.loads(json.dumps(doc))
        measured["builds"]["example"]["score"] = 1
        with self.assertRaises(ValueError):
            ident.check(measured)

    def test_public_site_covers_every_assembler_without_exceptions(self):
        self.assertEqual(ident.validate(SITE), 31)
        data = json.loads((SITE / "data/container-image-ids.json").read_text())
        self.assertEqual(data["builds"], {})
        self.assertEqual(data["identities"][
            "7eded2788631859bb0fbe6b6f84f3d28e12d0546e0b11dd5a019b72e1ec4c411"
        ]["container_image_id"],
            "bec004a8d0e134a06c39d45ee17d38dd53d1e536783ae61e80242143501c2a9a")
        remap = data["identities"][
            "e48989b92e8e2bc9574f98437f567c5704575f56d9efe1d9b0211eedd9c53c0d"]
        self.assertEqual(remap["container_image_id"],
                         "e48989b92e8e2bc9574f98437f567c5704575f56d9efe1d9b0211eedd9c53c0d")
        self.assertIn(remap["method"], ident.METHODS)
        self.assertTrue(assert_clean(SITE, include_browser=True))

    def test_tampered_or_dropped_public_data_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bench"
            shutil.copytree(SITE, root)
            path = root / "data/container-image-ids.json"
            original = json.loads(path.read_text())
            key = "7eded2788631859bb0fbe6b6f84f3d28e12d0546e0b11dd5a019b72e1ec4c411"
            for mutator in (
                    lambda d: d["identities"][key].update(
                        container_image_id="a" * 64),
                    lambda d: d["source"]["images"]["unicycler"].update(
                        container_image_id="a" * 64)):
                data = json.loads(json.dumps(original))
                mutator(data)
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    ident.validate(root)
            dropped = json.loads(json.dumps(original))
            dropped["identities"].pop(key)
            path.write_text(json.dumps(dropped))
            self.assertEqual(ident.validate(root), len(dropped["identities"]))

    def test_publisher_retains_identity_asset_with_fresh_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bench"
            shutil.copytree(SITE, root)
            # The live publisher rewrites just these two data files.
            for name in ("runs.json", "assembler-evidence.json"):
                (root / "data" / name).write_bytes(
                    (SITE / "data" / name).read_bytes())
            self.assertEqual(ident.validate(root), 31)
            output = Path(tmp) / "_site"
            build(output, root)
            asset = output / "bench/data/container-image-ids.json"
            self.assertTrue(asset.is_file())
            self.assertEqual(json.loads(asset.read_text())["schema"], ident.SCHEMA)

    def test_refresh_adds_verified_build_but_not_source_pinned(self):
        doc = document()
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, sha, _ = build_evidence(tmp)
            updated = ident.refresh(doc, preflight=preflight,
                                    inventory_sha256=sha, registry=registry,
                                    receipts=receipts)
            record = updated["identities"][UNKNOWN]
            self.assertEqual(record["container_image_id"], LOCAL)
            self.assertEqual(record["method"], ident.REPO_DIGEST)
            entry = updated["builds"]["fresh"]
            self.assertEqual(entry["image_sha256"], UNKNOWN)
            self.assertEqual(entry["container_image_id"], LOCAL)
            self.assertEqual(entry["source_branch"], "bench/assembler-fresh")
            self.assertEqual(ident.check(updated), 3)
            self.assertNotIn(UNKNOWN, doc["identities"])
            self.assertNotIn("fresh", doc["builds"])
            pinned = json.loads(json.dumps(registry))
            pinned["candidates"][0].update(
                status="source-pinned", image_sha256=None)
            with self.assertRaises(ValueError):
                ident.refresh(doc, preflight=preflight, inventory_sha256=sha,
                              registry=pinned, receipts=receipts)

    def test_refresh_tamper_and_ambiguity_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, sha, path = build_evidence(tmp)
            doc = document()
            receipt = json.loads(path.read_text())
            receipt["native_binary_sha256"] = "f" * 64
            path.write_text(json.dumps(receipt))
            with self.assertRaises(ValueError):
                ident.refresh(doc, preflight=preflight, inventory_sha256=sha,
                              registry=registry, receipts=receipts)
            path.write_text(json.dumps({"schema": ident.RECEIPT_SCHEMA,
                "tool_id": "fresh", "image_sha256": UNKNOWN,
                "source_commit": SOURCE, "adapter_commit": ADAPTER,
                "native_binary_sha256": "a" * 64, "pilot": False,
                "benchmark": False, "qualifying": False}))
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            registry["candidates"][0]["image_evidence"]["sha256"] = sha
            ambiguous = json.loads(json.dumps(preflight))
            ambiguous["images"]["other"] = {"bound": UNKNOWN,
                                            "local_id": "a" * 64}
            with self.assertRaises(ValueError):
                ident.refresh(doc, preflight=ambiguous, inventory_sha256=sha,
                              registry=registry, receipts=receipts)
            conflicted = document()
            conflicted["identities"][UNKNOWN] = {
                "container_image_id": "a" * 64, "status": "verified",
                "method": ident.ATTESTED, "evidence": "older-source"}
            with self.assertRaises(ValueError):
                ident.refresh(conflicted, preflight=preflight,
                              inventory_sha256=sha, registry=registry,
                              receipts=receipts)

    def test_publisher_imports_verified_build_asset_atomically(self):
        from unittest.mock import patch
        from assembler_bench import px_cohort_ingest as publisher

        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            shutil.copytree(SITE, site)
            receipts, registry, preflight, _, _ = build_evidence(tmp)
            registry_path = Path(tmp) / "registry.json"
            registry_path.write_text(json.dumps(registry))
            preflight_path = Path(tmp) / "preflight.json"
            preflight_path.write_text(json.dumps(preflight, sort_keys=True))
            evidence = json.loads((site / "data/assembler-evidence.json").read_text())
            report = json.loads((site / "data/runs.json").read_text())
            asset = site / "data/container-image-ids.json"
            identity = {"preflight": preflight_path, "receipts": receipts}
            with patch.object(publisher, "ingest",
                              return_value=(evidence, report, [], {})), \
                 patch("assembler_bench.site_build.validate_public_site"):
                publisher.publish(site, Path(tmp) / "root", Path(tmp) / "real",
                                  registry_path=registry_path,
                                  identity_evidence=identity)
            updated = json.loads(asset.read_text())
            self.assertEqual(updated["identities"][UNKNOWN]["container_image_id"],
                             LOCAL)
            self.assertEqual(updated["builds"]["fresh"]["image_sha256"], UNKNOWN)
            self.assertEqual(json.loads((site / "data/runs.json").read_text()),
                             report)
            self.assertEqual(json.loads(
                (site / "data/assembler-evidence.json").read_text()), evidence)
            # A mismatched source fails before any asset is written.
            drifted = json.loads(json.dumps(preflight))
            drifted["images"]["fresh"]["bound"] = "a" * 64
            preflight_path.write_text(json.dumps(drifted, sort_keys=True))
            with patch.object(publisher, "ingest",
                              return_value=(evidence, report, [], {})), \
                 patch("assembler_bench.site_build.validate_public_site"):
                with self.assertRaises(ValueError):
                    publisher.publish(site, Path(tmp) / "root",
                                      Path(tmp) / "real",
                                      registry_path=registry_path,
                                      identity_evidence=identity)
            self.assertEqual(asset.read_bytes(),
                             json.dumps(updated, sort_keys=True,
                                        separators=(",", ":")).encode() + b"\n")

    def test_refresh_preserves_history_and_never_marks_measured(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, sha, _ = build_evidence(tmp)
            doc = document()
            historic = "a" * 64
            doc["identities"][historic] = {
                "container_image_id": historic, "status": "verified",
                "method": ident.ATTESTED, "evidence": "old-attestation"}
            updated = ident.refresh(doc, preflight=preflight,
                                    inventory_sha256=sha, registry=registry,
                                    receipts=receipts)
            measured = ident.refresh(updated, preflight=preflight,
                                     inventory_sha256=sha, registry=registry,
                                     receipts=receipts, measured=("fresh",))
            self.assertNotIn("fresh", measured["builds"])
            self.assertEqual(measured["identities"][historic],
                             doc["identities"][historic])
            self.assertEqual(measured["identities"][LEGACY],
                             doc["identities"][LEGACY])
            self.assertEqual(measured["identities"][UNKNOWN]["container_image_id"],
                             LOCAL)
            self.assertEqual(ident.check(measured), 4)

    def test_shared_verified_digest_adds_build_entry_for_each_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = build_evidence(Path(tmp) / "a", tool="tool-a",
                                   bound=MANIFEST, local_id=LOCAL)
            second = build_evidence(Path(tmp) / "b", tool="tool-b",
                                    bound=MANIFEST, local_id=LOCAL)
            doc = document()  # MANIFEST is already a verified identity.
            once = ident.refresh(doc, preflight=first[2],
                                 inventory_sha256=first[3], registry=first[1],
                                 receipts=first[0])
            twice = ident.refresh(once, preflight=second[2],
                                  inventory_sha256=second[3],
                                  registry=second[1], receipts=second[0])
            self.assertIn("tool-a", twice["builds"])
            self.assertIn("tool-b", twice["builds"])
            self.assertEqual(twice["identities"][MANIFEST],
                             doc["identities"][MANIFEST])
            self.assertEqual(ident.check(twice), 2)
            measured = ident.refresh(twice, preflight=second[2],
                                     inventory_sha256=second[3],
                                     registry=second[1], receipts=second[0],
                                     measured=("tool-b",))
            self.assertIn("tool-a", measured["builds"])
            self.assertNotIn("tool-b", measured["builds"])

    def test_attested_evidence_preserved_when_local_id_is_reverified(self):
        doc = document()
        doc["identities"][LEGACY] = {
            "container_image_id": LEGACY, "status": "verified",
            "method": ident.ATTESTED, "evidence": "historical-attestation"}
        with tempfile.TemporaryDirectory() as tmp:
            receipt = build_evidence(tmp, tool="fresh", bound=LEGACY,
                                     local_id=LEGACY)
            updated = ident.refresh(doc, preflight=receipt[2],
                                    inventory_sha256=receipt[3],
                                    registry=receipt[1], receipts=receipt[0])
            self.assertEqual(updated["identities"][LEGACY],
                             doc["identities"][LEGACY])
            self.assertEqual(updated["builds"]["fresh"]["container_image_id"],
                             LEGACY)
            self.assertEqual(ident.check(updated), 2)

    def test_real_registry_shape_and_adapter_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, sha, _ = build_evidence(tmp)
            self.assertIsNone(registry["candidates"][0]["adapter_commit"])
            updated = ident.refresh(document(), preflight=preflight,
                                    inventory_sha256=sha, registry=registry,
                                    receipts=receipts)
            self.assertEqual(updated["builds"]["fresh"]["adapter_commit"], ADAPTER)
            conflicted = json.loads(json.dumps(registry))
            conflicted["candidates"][0]["adapter_commit"] = "f" * 40
            with self.assertRaises(ValueError):
                ident.refresh(document(), preflight=preflight,
                              inventory_sha256=sha, registry=conflicted,
                              receipts=receipts)

    def test_historical_digest_survives_new_verified_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, sha, _ = build_evidence(tmp)
            doc = document()
            doc["source"]["images"]["fresh"] = {
                "bound": LEGACY, "container_image_id": LEGACY}
            doc["identities"][LEGACY] = {
                "container_image_id": LEGACY, "status": "verified",
                "method": ident.LOCAL_ID, "evidence": "historical-store"}
            updated = ident.refresh(doc, preflight=preflight,
                                    inventory_sha256=sha, registry=registry,
                                    receipts=receipts)
            source = updated["source"]["images"]
            self.assertEqual(source["fresh"], {
                "bound": LEGACY, "container_image_id": LEGACY})
            self.assertEqual(source["fresh@" + UNKNOWN], {
                "bound": UNKNOWN, "container_image_id": LOCAL})
            self.assertEqual(updated["identities"][LEGACY][
                "container_image_id"], LEGACY)
            self.assertEqual(updated["identities"][UNKNOWN][
                "container_image_id"], LOCAL)
            self.assertEqual(ident.check(updated), 3)

    def test_terminal_failure_without_score_counts_as_measured(self):
        from assembler_bench.px_cohort_ingest import measured_tools
        evidence = {"assemblers": [
            {"id": "failed", "cases": [{"outcome": "failure",
                                        "failure_reason": "guard",
                                        "score": None}]},
            {"id": "scored", "cases": [{"score": 12.5}]},
            {"id": "unbuilt", "cases": []}]}
        self.assertEqual(measured_tools(evidence), {"failed", "scored"})

    def test_production_refresh_cli_with_real_registry_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, _, _ = build_evidence(tmp)
            registry_path = Path(tmp) / "registry.json"
            registry_path.write_text(json.dumps(registry))
            preflight_path = Path(tmp) / "preflight.json"
            preflight_path.write_text(json.dumps(preflight, sort_keys=True))
            output = Path(tmp) / "staged-asset.json"
            command = [sys.executable, "-m",
                       "benchmarks.assembler_bench.container_image_identity",
                       "--site", str(SITE), "--preflight", str(preflight_path),
                       "--registry", str(registry_path), "--receipts",
                       str(receipts), "--output", str(output)]
            done = subprocess.run(command, cwd=Path(__file__).resolve().parents[1],
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("CONTAINER_IMAGE_IDS_REFRESHED", done.stdout)
            staged = json.loads(output.read_text())
            self.assertEqual(staged["identities"][UNKNOWN]["container_image_id"],
                             LOCAL)
            self.assertEqual(ident.check(staged), 32)
            tampered = json.loads(json.dumps(preflight))
            tampered["images"]["fresh"]["bound"] = "a" * 64
            preflight_path.write_text(json.dumps(tampered, sort_keys=True))
            failed = subprocess.run(command, cwd=Path(__file__).resolve().parents[1],
                                    capture_output=True, text=True, timeout=30)
            self.assertNotEqual(failed.returncode, 0)

    def test_measured_legacy_receipt_without_branch_does_not_block(self):
        doc = document()
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, sha, path = build_evidence(
                tmp, tool="fermi-lite")
            receipt = json.loads(path.read_text())
            receipt.pop("adapter_branch")  # older genuine receipts omit it
            path.write_text(json.dumps(receipt))
            receipt_sha = hashlib.sha256(path.read_bytes()).hexdigest()
            registry["candidates"][0]["image_evidence"]["sha256"] = receipt_sha
            updated = ident.refresh(doc, preflight=preflight,
                                    inventory_sha256=sha, registry=registry,
                                    receipts=receipts,
                                    measured=("fermi-lite",))
            self.assertEqual(updated["identities"][UNKNOWN][
                "container_image_id"], LOCAL)
            self.assertNotIn("fermi-lite", updated["builds"])
            self.assertNotIn("build-only", json.dumps(updated["builds"]))

    def test_unmeasured_candidate_with_branch_keeps_build_provenance(self):
        doc = document()
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, sha, _ = build_evidence(tmp)
            updated = ident.refresh(doc, preflight=preflight,
                                    inventory_sha256=sha, registry=registry,
                                    receipts=receipts)
            self.assertEqual(updated["builds"]["fresh"]["source_branch"],
                             "bench/assembler-fresh")
            self.assertEqual(updated["builds"]["fresh"]["container_image_id"],
                             LOCAL)

    def test_unmeasured_receipt_without_branch_keeps_verified_id(self):
        doc = document()
        with tempfile.TemporaryDirectory() as tmp:
            receipts, registry, preflight, sha, path = build_evidence(tmp)
            receipt = json.loads(path.read_text())
            receipt.pop("adapter_branch")  # genuine guarded build receipt
            path.write_text(json.dumps(receipt))
            registry["candidates"][0]["image_evidence"]["sha256"] = hashlib.sha256(
                path.read_bytes()).hexdigest()
            updated = ident.refresh(doc, preflight=preflight,
                                    inventory_sha256=sha, registry=registry,
                                    receipts=receipts)
            entry = updated["builds"]["fresh"]
            self.assertEqual(entry["container_image_id"], LOCAL)
            self.assertIsNone(entry["source_branch"])
            self.assertEqual(ident.check(updated), 3)


if __name__ == "__main__":
    unittest.main()
