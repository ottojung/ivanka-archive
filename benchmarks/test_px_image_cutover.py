"""Hermetic proofs for the Unicycler registry/checkpoint cutover contract."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assembler_bench import px_cohort_scheduler as sched
from assembler_bench import px_image_cutover as cutover

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "benchmarks/assembler_bench/exploratory_candidates.json"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    return path


class RegistryPromotionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.active = self.root / "active.json"
        self.staged = self.root / "staged.json"
        self.active.write_bytes(REGISTRY.read_bytes())
        document = json.loads(REGISTRY.read_bytes())
        item = next(x for x in document["candidates"] if x["id"] == "unicycler")
        item.update(status="image-pinned", image_sha256=cutover.EXPECTED_DIGEST,
                    image_evidence={"path": str(self.root / "image.json"),
                                    "sha256": "a" * 64},
                    pilot_evidence={"path": str(self.root / "pilot.json"),
                                    "sha256": "b" * 64})
        write_json(self.staged, document)

    def test_one_row_promotion_only(self):
        plan = cutover.registry_promotion_plan(self.active, self.staged)
        self.assertEqual(plan["tool"], "unicycler")
        self.assertEqual(plan["image_sha256"], cutover.EXPECTED_DIGEST)

    def test_wider_registry_drift_fails_closed(self):
        document = json.loads(self.staged.read_bytes())
        other = next(x for x in document["candidates"] if x["id"] == "skesa")
        other["status"] = "benchmarked"
        write_json(self.staged, document)
        with self.assertRaisesRegex(ValueError, "more than unicycler"):
            cutover.registry_promotion_plan(self.active, self.staged)

    def test_promotion_backs_up_and_installs_exact_bytes(self):
        old = self.active.read_bytes()
        staged = self.staged.read_bytes()
        result = cutover.apply_registry_promotion(
            self.active, self.staged, self.root / "backup" / "registry.json")
        self.backup_digest = result["backup_sha256"]
        self.assertEqual((self.root / "backup/registry.json").read_bytes(), old)
        self.assertEqual(self.active.read_bytes(), staged)
        self.assertEqual(result["installed_sha256"], cutover.digest(self.active))
        self.assertEqual(cutover.restore_from_backup(
            self.active, self.root / "backup/registry.json"),
            hashlib.sha256(old).hexdigest())

    def test_interrupted_replace_leaves_original_bytes(self):
        original = self.active.read_bytes()

        def fail(*args, **kwargs):
            raise OSError("simulated interruption before os.replace")

        with patch.object(cutover.os, "replace", side_effect=fail):
            with self.assertRaises(OSError):
                cutover.apply_registry_promotion(
                    self.active, self.staged,
                    self.root / "backup" / "registry.json")
        self.assertEqual(self.active.read_bytes(), original)
        leftovers = list(self.root.glob(".*cutover-*"))
        self.assertEqual(leftovers, [])

    def test_tampered_backup_fails_closed_on_restore(self):
        original = self.active.read_bytes()
        backup = self.root / "backup" / "registry.json"
        result = cutover.apply_registry_promotion(self.active, self.staged, backup)
        backup.write_bytes(b"tampered" + backup.read_bytes())
        with self.assertRaisesRegex(ValueError, "backup digest drift"):
            cutover.restore_from_backup(self.active, backup,
                                        result["backup_sha256"])
        self.assertEqual(self.active.read_bytes(), self.staged.read_bytes())
        self.assertNotEqual(self.active.read_bytes(), original)


class CheckpointReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.active = self.root / "active.json"
        self.promoted = self.root / "promoted.json"
        self.active.write_bytes(REGISTRY.read_bytes())
        self.promoted.write_bytes(REGISTRY.read_bytes())
        arm = {"tool_id": "skesa", "cohort": "physical", "alias": "PX-R001"}
        base = {"schema": sched.SCHEMA, "qualifying": False,
                "frozen_seven_manifest_sha256": "d" * 64,
                "tools": ["skesa"], "expected_counts": {},
                "total_arms": 1, "pending": [arm]}
        self.plan_active = dict(base, registry_sha256="c" * 64)
        self.plan_promoted = dict(base, registry_sha256="e" * 64)

        def build(registry, source, root):
            return (self.plan_promoted if Path(registry) == self.promoted
                    else self.plan_active)

        self.build = build
        self.previous = write_json(sched.checkpoint_path(self.root), {
            "schema": sched.CHECKPOINT_SCHEMA,
            "plan_sha256": sched._plan_digest(self.plan_active),
            "completed": ["skesa-physical-PX-R001"]})
        self.previous_digest = hashlib.sha256(self.previous.read_bytes()).hexdigest()

    def test_checkpoint_rebind_preserves_completed_receipt_ids(self):
        result = cutover.reconcile_checkpoint(
            self.root, self.promoted, None,
            self.root / "backup/checkpoint.json",
            active_registry=self.active, build=self.build)
        state = json.loads(sched.checkpoint_path(self.root).read_bytes())
        self.assertEqual(state["schema"], sched.CHECKPOINT_SCHEMA)
        self.assertEqual(state["plan_sha256"], result["new_plan_sha256"])
        self.assertEqual(state["completed"], ["skesa-physical-PX-R001"])
        self.assertEqual(
            hashlib.sha256((self.root / "backup/checkpoint.json").read_bytes()).hexdigest(),
            self.previous_digest)
        self.assertEqual(result["completed_preserved"], 1)
        self.assertEqual(cutover.restore_from_backup(
            sched.checkpoint_path(self.root),
            self.root / "backup/checkpoint.json"), self.previous_digest)

    def test_interrupted_checkpoint_backup_leaves_no_truncated_backup(self):
        checkpoint = sched.checkpoint_path(self.root)
        original = checkpoint.read_bytes()
        backup = self.root / "backup" / "checkpoint.json"

        def fail(*args, **kwargs):
            raise OSError("simulated interruption before os.replace")

        with patch.object(cutover.os, "replace", side_effect=fail):
            with self.assertRaises(OSError):
                cutover.reconcile_checkpoint(
                    self.root, self.promoted, None, backup,
                    active_registry=self.active, build=self.build)
        # Both the backup and the checkpoint are published via os.replace; an
        # interruption before that rename leaves neither truncated nor a backup
        # written in place.
        self.assertEqual(checkpoint.read_bytes(), original)
        self.assertFalse(backup.exists())
        self.assertEqual(list(backup.parent.glob(".*cutover-*")), [])

    def test_tampered_checkpoint_backup_fails_closed_on_restore(self):
        checkpoint = sched.checkpoint_path(self.root)
        backup = self.root / "backup" / "checkpoint.json"
        result = cutover.reconcile_checkpoint(
            self.root, self.promoted, None, backup,
            active_registry=self.active, build=self.build)
        rebound = checkpoint.read_bytes()
        backup.write_bytes(b"tampered" + backup.read_bytes())
        with self.assertRaisesRegex(ValueError, "backup digest drift"):
            cutover.restore_from_backup(checkpoint, backup,
                                        result["backup_sha256"])
        self.assertEqual(checkpoint.read_bytes(), rebound)

    def test_stale_checkpoint_plan_fails_closed(self):
        write_json(sched.checkpoint_path(self.root), {
            "schema": sched.CHECKPOINT_SCHEMA, "plan_sha256": "b" * 64,
            "completed": ["skesa-physical-PX-R001"]})
        with self.assertRaisesRegex(ValueError, "does not match active registry"):
            cutover.reconcile_checkpoint(
                self.root, self.promoted, None,
                self.root / "backup/checkpoint.json",
                active_registry=self.active, build=self.build)

    def test_unknown_completed_receipt_fails_closed(self):
        write_json(sched.checkpoint_path(self.root), {
            "schema": sched.CHECKPOINT_SCHEMA,
            "plan_sha256": sched._plan_digest(self.plan_active),
            "completed": ["unicycler-physical-PX-R999"]})
        with self.assertRaisesRegex(ValueError, "no longer known"):
            cutover.reconcile_checkpoint(
                self.root, self.promoted, None,
                self.root / "backup/checkpoint.json",
                active_registry=self.active, build=self.build)


if __name__ == "__main__":
    unittest.main()
