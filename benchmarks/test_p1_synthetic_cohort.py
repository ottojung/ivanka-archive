"""Source-only roster and terminal retention tests; no live Podman."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks.expanded import p1_synthetic_cohort as c
from benchmarks.expanded import p1_bounded_pilot_runner as runner
from benchmarks.retained_artifacts import RetentionGateError


def ids():
    return [f"family{i // 16}-s{i % 16:03d}" for i in range(464)]


def manifest(roster, digest="0"*64):
    return {"residual_cases": [], "control_cases": [],
            "synthetic_cohort": {"case_ids": roster, "cohort_sha256": digest}}


class FullRosterTests(unittest.TestCase):
    def test_exact_complete_roster_and_subset_compatible(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cohort.json"
            path.write_text(json.dumps({"cases": [{"id": n} for n in ids()]}))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            m = manifest(ids()[::-1], digest)
            c.verify_full_roster(m, path, digest)
            self.assertEqual(runner.explicit_cases(m), tuple(ids()[::-1]))
            self.assertEqual(runner.physical_case_specs(m), {})
            with self.assertRaises(ValueError):
                c.verify_full_roster(manifest(ids(), "f"*64), path, digest)
            wrong = ids()
            wrong[0] = "other-s000"
            with self.assertRaises(ValueError):
                c.verify_full_roster(manifest(wrong, digest), path, digest)

    def test_rejects_duplicate_partial_unsafe_and_mixed_designs(self):
        for bad in (ids()[:-1], ids()[:-1]+[ids()[0]],
                    ids()[:-1]+["../foo-s000"]):
            with self.assertRaises(ValueError):
                c.full_cases(manifest(bad))
        for key, value in (("physical_canary", {}),
                           ("physical_cohort", {}),
                           ("control_cases", ["clonal-s000"])):
            m = manifest(ids())
            m[key] = value
            with self.assertRaises(ValueError):
                c.full_cases(m)

    def test_old_pilot_design_unchanged(self):
        m = {"residual_cases": [str(i) for i in range(6)],
             "control_cases": ["a", "b"],
             "physical_canary": {"case_id": "physical-canary-R042"}}
        self.assertIsNone(c.full_cases(m))
        self.assertEqual(runner.explicit_cases(m), tuple(m["residual_cases"]+m["control_cases"]))
        self.assertEqual(set(runner.physical_case_specs(m)), {"physical-canary-R042"})


class SyntheticRetentionTests(unittest.TestCase):
    def fixture(self, root, success=True):
        (root / "scratch").mkdir()
        (root / "scratch/discard.sam").write_text("temporary")
        (root / "scratch/assembly_test").mkdir()
        (root / "scratch/assembly_test/contigs.fasta").write_text(">a\nACGT\n")
        final = root / "conseq.csv"
        final.write_text("fixture")
        row = {"guard": {"status": "completed", "teardown": {
            "cid": "a"*64, "fresh_absence_check": True, "container_removed": True}},
            "result": {"status": "success" if success else "failed",
                       "container_dead": True, "source_hashes": {"image_id": "b"*64},
                       "final_dominant": {"conseq_csv_sha256": hashlib.sha256(final.read_bytes()).hexdigest()},
                       "error": None if success else "no assembly", "exit_code": 0 if success else 1}}
        (root / "case.json").write_text(json.dumps(row))
        return row

    def test_success_and_real_failure_retire_only_scratch(self):
        for success in (True, False):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                row = self.fixture(root, success)
                result = c.retain_terminal(root, row, {}, inspect=lambda *_: False)
                self.assertTrue(result["retired"])
                self.assertEqual(json.loads((root / "case.json").read_text()), row)
                self.assertFalse((root / "scratch").exists())
                self.assertTrue((root / "assembly_test/contigs.fasta").is_file())
                self.assertEqual((root / "conseq.csv").read_text(), "fixture")
                sealed = json.loads((root / "terminal_evidence.json").read_text())
                self.assertEqual(sealed["candidate"], row["result"])
                self.assertEqual("metrics" in sealed, success)
                self.assertEqual("failure" in sealed, not success)

    def test_live_cid_missing_proof_and_corrupt_score_preserve_scratch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = self.fixture(root)
            with self.assertRaises(RetentionGateError):
                c.retain_terminal(root, row, {}, inspect=lambda *_: True)
            self.assertTrue((root / "scratch/discard.sam").is_file())
            row["guard"]["teardown"]["fresh_absence_check"] = False
            (root / "case.json").write_text(json.dumps(row))
            with self.assertRaises(RetentionGateError):
                c.retain_terminal(root, row, {}, inspect=lambda *_: False)
            row["guard"]["teardown"]["fresh_absence_check"] = True
            (root / "case.json").write_text(json.dumps(row))
            (root / "conseq.csv").write_text("corrupt")
            with self.assertRaises(RetentionGateError):
                c.retain_terminal(root, row, {}, inspect=lambda *_: False)
            self.assertTrue((root / "scratch/discard.sam").is_file())


class PostScoreFailureTests(unittest.TestCase):
    def test_score_failure_keeps_completed_exact_cid_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = root / "case"
            case.mkdir()
            hashes = {"reads/R1.fastq.gz": "a" * 64,
                      "reads/R2.fastq.gz": "b" * 64,
                      "hidden-truth/haplotypes.fasta": "c" * 64}
            (case / "manifest.json").write_text(json.dumps({
                "sha256": hashes, "score_model_revision": 2,
                "hidden_truth_file": "hidden-truth/haplotypes.fasta"}))
            proof = {"cid": "d" * 64, "fresh_absence_check": True,
                     "container_removed": True}
            observations = {"complete_tree_samples": 10,
                            "tree_samples_with_positive_reread": 1,
                            "positive_reread_member_observations": 2,
                            "max_reread_members_in_one_sample": 2}
            guarded = {"status": "completed", "result": {
                "teardown": proof, "rss_reread_observations": observations}}
            with (patch.object(runner, "verify_case_hashes", return_value=hashes),
                  patch.object(runner, "candidate_source_hashes", return_value={}),
                  patch.object(runner, "_public_diagnostics", return_value={}),
                  patch.object(runner.guard_stop, "arm"),
                  patch.object(runner.p1_harness, "run_prospective", return_value=guarded),
                  patch.object(runner, "score_case", side_effect=ValueError("no score"))):
                row = runner.run_case(case_id="fixture", role="synthetic", case_dir=case,
                    destination=root / "out", image="b" * 64, commit="c" * 40,
                    timer=root / "timer.py", env={}, owner="fixture-owner",
                    lock_path=root / "lock", stop_path=root / "STOP", lease_root=root,
                    disk_path=root, watchdog_path=root / "alive", watchdog_graphroot=root)
            self.assertEqual(row["result"]["status"], "failed")
            self.assertIsNone(row["result"]["score"])
            self.assertEqual(row["guard"]["teardown"], proof)
            self.assertEqual(row["guard"]["rss_reread_observations"], observations)
            self.assertEqual(json.loads((root/"out/case.json").read_text()), row)
            self.assertEqual(c.terminal_cid(row), proof["cid"])
