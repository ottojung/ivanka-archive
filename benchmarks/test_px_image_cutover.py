"""Hermetic proofs for the Unicycler registry/checkpoint cutover contract."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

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
        self.assertEqual((self.root / "backup/registry.json").read_bytes(), old)
        self.assertEqual(self.active.read_bytes(), staged)
        self.assertEqual(result["installed_sha256"], cutover.digest(self.active))
        self.assertEqual(cutover.restore_from_backup(
            self.active, self.root / "backup/registry.json"),
            hashlib.sha256(old).hexdigest())


class CheckpointReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.registry = self.root / "registry.json"
        self.registry.write_bytes(REGISTRY.read_bytes())
        self.previous = write_json(sched.checkpoint_path(self.root), {
            "schema": sched.CHECKPOINT_SCHEMA, "plan_sha256": "b" * 64,
            "completed": ["skesa-physical-PX-R001"]})
        self.previous_digest = hashlib.sha256(self.previous.read_bytes()).hexdigest()
        arm = {"tool_id": "skesa", "cohort": "physical", "alias": "PX-R001"}
        self.plan = {
            "schema": sched.SCHEMA, "qualifying": False,
            "registry_sha256": "c" * 64,
            "frozen_seven_manifest_sha256": "d" * 64,
            "tools": ["skesa"], "expected_counts": {},
            "total_arms": 1, "pending": [arm]}

    def test_checkpoint_rebind_preserves_completed_receipt_ids(self):
        result = cutover.reconcile_checkpoint(
            self.root, self.registry, None,
            self.root / "backup/checkpoint.json",
            build=lambda *args: self.plan)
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

    def test_unknown_completed_receipt_fails_closed(self):
        write_json(sched.checkpoint_path(self.root), {
            "schema": sched.CHECKPOINT_SCHEMA, "plan_sha256": "b" * 64,
            "completed": ["unicycler-physical-PX-R999"]})
        with self.assertRaisesRegex(ValueError, "no longer known"):
            cutover.reconcile_checkpoint(
                self.root, self.registry, None,
                self.root / "backup/checkpoint.json",
                build=lambda *args: self.plan)


if __name__ == "__main__":
    unittest.main()
