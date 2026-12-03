from pathlib import Path
import tempfile
import unittest

from benchmarks import retained_artifacts as r
from benchmarks.retention_policy import allowed, TABLES
from benchmarks.podman_full_micall import OUTPUT_NAMES


class RetentionPolicyTests(unittest.TestCase):
    def test_metric_dependencies_and_no_extension_wildcards(self):
        self.assertTrue(set(OUTPUT_NAMES) <= TABLES)
        for name in ("conseq.csv", "conseq_all.csv", "nuc.csv", "remap_counts.csv",
                     "nuc.csv.zst", "nuc.csv.zst.meta.json", "scratch_nuc.csv",
                     "exact_coverage.json", "assembly_ivanka/contigs.fasta",
                     "assembly_ivanka/seeds.fasta", "logs/launcher.stderr.log"):
            self.assertTrue(allowed(name), name)
        for name in ("random.csv", "random.json", "random.log", "extra.fasta",
                     "prelim.csv", "scratch/random.csv", "scratch.tar.gz",
                     "foo/nuc.csv", "assembly_ivanka/nested/contigs.fasta",
                     "assembly_ivanka/arbitrary.log", "unknown.csv.zst.meta.json",
                     "../conseq.csv", "/nuc.csv", "coverage_maps/plot.png"):
            self.assertFalse(allowed(name), name)

    def test_full_tree_filter_rejects_unknown_artifacts_and_keeps_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            arm=Path(tmp).resolve()/"arm"
            scratch=arm/"scratch"
            scratch.mkdir(parents=True)
            native=scratch/"assembly_test"
            native.mkdir()
            (native/"contigs.fasta").write_text("ACGT")
            (native/"new-graph.gfa").write_text("temporary")
            (scratch/"nuc.csv").write_text("nuc")
            (scratch/"future.csv").write_text("temporary")
            (arm/"unknown.json").write_text("{}")
            (arm/"future.log").write_text("temporary")
            (arm/"prelim.csv").write_text("temporary")
            (arm/"podman.log").write_text("log")
            (arm/"stdout.log").write_text("legacy log")
            (arm/"extra").mkdir()
            (arm/"extra/nuc.csv").write_text("not a final")
            outside=arm.parent/"outside"
            outside.write_text("untouched")
            (arm/"symlink").symlink_to(outside)
            source={"image_id":"a"*64}
            seal,_=r.seal_terminal_evidence(arm,{"metrics":{"outputs":{
                "nuc.csv":{"sha256":r._hash(scratch/"nuc.csv")}}},
                "native_outputs":r.native_artifacts(arm)},source)
            with self.assertRaises(r.RetentionGateError):
                r.terminal_retire(arm,evidence_path=seal,source_hashes=source,container_dead=False)
            self.assertTrue((arm/"unknown.json").exists())
            result=r.terminal_retire(arm,evidence_path=seal,source_hashes=source,
                                     container_dead=True,compress_tables=False)
            self.assertTrue(result["policy_verified"])
            self.assertEqual({str(p.relative_to(arm)) for p in arm.rglob("*") if p.is_file()},
                {"nuc.csv","podman.log","stdout.log","assembly_test/contigs.fasta",
                 "terminal_evidence.json","terminal_evidence.json.sha256"})
            self.assertEqual(outside.read_text(),"untouched")
            replay=r.terminal_retire(arm,evidence_path=seal,source_hashes=source,
                                    container_dead=True,compress_tables=False)
            self.assertEqual(replay["removed_unlisted_files"],0)

    def test_unknown_sealed_output_refuses_before_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            arm=Path(tmp).resolve()
            scratch=arm/"scratch"
            scratch.mkdir()
            unknown=scratch/"unknown.csv"
            unknown.write_text("receipt dependency")
            source={"image_id":"a"*64}
            seal,_=r.seal_terminal_evidence(arm,{"metrics":{"outputs":{
                "unknown.csv":{"sha256":r._hash(unknown)}}}},source)
            with self.assertRaisesRegex(r.RetentionGateError,"unlisted scored output"):
                r.terminal_retire(arm,evidence_path=seal,source_hashes=source,container_dead=True)
            self.assertTrue(unknown.exists())


    def test_sam_metric_survives_raw_scratch_deletion(self):
        from benchmarks.assembler_bench.sam_metrics import public_diagnostics
        with tempfile.TemporaryDirectory() as tmp:
            arm=Path(tmp).resolve()
            scratch=arm/"scratch"
            scratch.mkdir()
            sam=scratch/"temp.sam"
            sam.write_bytes(b"read1\t0\tref\t1\t60\t2S3M\t*\t0\t0\tAAAAA\tIIIII\n")
            original=public_diagnostics(arm)["mapping"]
            self.assertEqual(original["status"],"measured")
            source={"image_id":"a"*64}
            seal,_=r.seal_terminal_evidence(arm,{"failure":{"error":"fixture"}},source)
            r.terminal_retire(arm,evidence_path=seal,source_hashes=source,
                              container_dead=True,compress_tables=False)
            self.assertFalse(sam.exists())
            self.assertEqual(public_diagnostics(arm)["mapping"],original)


class CleanupCommandTests(unittest.TestCase):
    def test_unsealed_directory_is_not_authority(self):
        from benchmarks.clean_run import clean_one, SharedStore
        with tempfile.TemporaryDirectory() as tmp:
            arm=Path(tmp).resolve()/"arm"
            arm.mkdir()
            (arm/"nuc.csv").write_text("counts")
            store=SharedStore(arm.parent/"shared")
            self.assertEqual(clean_one(arm,store,False)["status"],"conformant_unverified")
            (arm/"arbitrary.log").write_text("unlisted")
            for apply in (False,True):
                with self.assertRaisesRegex(ValueError,"no independently bound terminal seal"):
                    clean_one(arm,store,apply)
                self.assertTrue((arm/"arbitrary.log").exists())

    def test_cli_plan_and_apply_share_terminal_filter(self):
        from unittest.mock import patch
        from benchmarks.clean_run import clean_sealed
        from contextlib import nullcontext
        with tempfile.TemporaryDirectory() as tmp:
            arm=Path(tmp).resolve()/"arm"
            arm.mkdir()
            (arm/"unknown.csv").write_text("discard")
            (arm/"nuc.csv").write_text("counts")
            source={"image_id":"a"*64}
            evidence={"metrics":{"outputs":{"nuc.csv":{"sha256":r._hash(arm/"nuc.csv")}}}}
            seal,_=r.seal_terminal_evidence(arm,evidence,source)
            bound=r._load_sealed_evidence(seal,source)
            class Store:
                root=arm.parent
                def dead(self,cid):
                    return True
                def lease_active(self,cid):
                    return False
            with patch("benchmarks.clean_run.sealed_binding",return_value=(bound,source,"b"*64,None)), patch("benchmarks.clean_run.resource_pool.locked",return_value=nullcontext()), patch("benchmarks.clean_run._active_fds",return_value=None):
                plan=clean_sealed(arm,Store(),False)
                self.assertEqual(plan["status"],"planned")
                self.assertTrue((arm/"unknown.csv").exists())
                result=clean_sealed(arm,Store(),True)
                self.assertTrue(result["policy_verified"])
                self.assertFalse((arm/"unknown.csv").exists())
                self.assertEqual((arm/"nuc.csv").read_text(),"counts")
