"""Terminal scratch deletion is default, never a new archive."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from benchmarks.expanded.p0_physical_retention import retain_completed
from benchmarks.retained_artifacts import RetentionGateError
from assembler_bench import px_retention as r, px_cohort_scheduler as s
from assembler_bench import remap_runner
from assembler_bench.remap_pilot_controller import RETENTION_SCHEMA


class EphemeralScratchTests(unittest.TestCase):
    def test_physical_guard_failure_deletes_scratch_not_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/"scratch"
            native = folder/"assembly_ivanka"
            native.mkdir(parents=True)
            (native/"contigs.fasta").write_text(">a\nACGT\n")
            (folder/"temp.sam").write_text("disposable")
            row = {"guard":{"status":"fail_closed","teardown":{"cid":"a"*64,
                   "container_removed":True,"fresh_absence_check":True}},
                   "result":{"status":"failed","error":"identity_lost",
                             "source_hashes":{"image_id":"b"*64}}}
            with self.assertRaises(RetentionGateError):
                retain_completed(root,row,{},inspect=lambda *_:True)
            self.assertTrue(folder.exists())
            result = retain_completed(root,row,{},inspect=lambda *_:False)
            self.assertTrue(result["retired"])
            self.assertFalse(folder.exists())
            self.assertFalse((root/"scratch.tar.gz").exists())
            self.assertTrue((root/"assembly_ivanka/contigs.fasta").exists())
            self.assertIn("failure",json.loads((root/"terminal_evidence.json").read_text()))

    def test_retryable_px_failure_retires_only_with_fresh_absence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            arm = dict(tool_id="minia",cohort="physical",alias="PX-R001",
                       source_commit="a"*40,adapter_commit="b"*40,image_sha256="c"*64,
                       input_sha256={"R1":"d"*64,"R2":"e"*64})
            receipt = s.record_outcome(root,arm,None,"failure",
                         failure_reason="identity_lost",runner_receipt_sha256="f"*64)
            output = r.arm_output_dir(root,arm)
            scratch = output/"scratch"
            scratch.mkdir(parents=True)
            (scratch/"temp.sam").write_text("disposable")
            (scratch/"conseq.csv").write_text("partial output")
            (output/"launcher.log").write_text("failure log")
            before = s.receipt_path(root,arm).read_bytes()
            report = {"retention_container_id":"1"*64,"runner_receipt_sha256":"f"*64}
            with patch.object(r,"_observed_dead",return_value=False):
                self.assertIsNone(r.retire_finished_arm(root,arm,receipt,report))
            self.assertTrue(scratch.exists())
            with patch.object(r,"_observed_dead",return_value=True):
                self.assertTrue(r.retire_finished_arm(root,arm,receipt,report)["retired"])
            self.assertFalse(scratch.exists())
            self.assertFalse((output/"scratch.tar.gz").exists())
            self.assertEqual((output/"conseq.csv").read_text(),"partial output")
            self.assertEqual(s.receipt_path(root,arm).read_bytes(),before)

    def test_failed_remap_requires_bound_local_receipt_and_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            alias = "R002"
            run_id = "remap-real-20261130t000000z-pxremap-r002-01234567"
            attempt = root/"remap/attempts"/(alias+"-"+run_id)
            scratch = attempt/"scratch"
            scratch.mkdir(parents=True)
            (scratch/"temp.sam").write_text("disposable")
            (scratch/"nuc.csv").write_text("scientific")
            logs = attempt/"logs"
            logs.mkdir()
            log = logs/"stderr.log"
            log.write_text("failure log")
            cid = "a"*64
            guard = {"bound_cid":cid,"observation_ended":True,
                     "teardown":{"cid":cid,"container_removed":True,"fresh_absence_check":True},
                     "unmount_proof":{"pilot_container_id":cid,"unmount_verified":True,
                                      "fresh_absence_check":True}}
            arm = {"alias":alias,"input_sha256":{"R1":"b"*64,"R2":"c"*64}}
            receipt = {"status":"failed","alias":alias,"run_id":run_id,"score":None,
                       "seconds":None,"failure_reason":"exit_1","inputs":{"read_sha256":arm["input_sha256"]},
                       "guard_receipt":guard,"resource":{"bound_cid":cid,"guard_receipt":guard},
                       "outputs":{}}
            receipt["receipt_sha256"] = remap_runner.digest(receipt)
            original = attempt/"receipt.json"
            original.write_text(json.dumps(receipt))
            (attempt/"retention.json").write_text(json.dumps({"schema":RETENTION_SCHEMA,
                "attempt_dir":str(attempt),"receipt_sha256":s.sha256_file(original),"retained":True,
                "logs":{log.name:s.sha256_file(log)},"missing_logs":{},"log_integrity_failure":{}}))
            with patch.object(r,"_observed_dead",return_value=False):
                self.assertIsNone(r.retire_failed_remap(root,arm,attempt,receipt))
            self.assertTrue(scratch.exists())
            with patch.object(r,"_observed_dead",return_value=True):
                log.write_text("changed")
                self.assertIsNone(r.retire_failed_remap(root,arm,attempt,receipt))
                log.write_text("failure log")
                self.assertTrue(r.retire_failed_remap(root,arm,attempt,receipt)["retired"])
            self.assertFalse(scratch.exists())
            self.assertFalse((attempt/"scratch.tar.gz").exists())
            self.assertEqual((attempt/"nuc.csv").read_text(),"scientific")

    def test_legacy_checkpoint_retires_proven_dead_failure_only(self):
        from benchmarks.expanded import micall_retention as old
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            folder = root/"case"
            folder.mkdir()
            row = {"id":"case","cohort":"synthetic","family":"fixture",
                   "truth_validation":{},"input_sha256":"a"*64,"results":{}}
            for name, stage, cid in (("dead","complete","b"*64),
                                    ("unknown","wait","c"*64)):
                arm = folder/name
                (arm/"scratch").mkdir(parents=True)
                (arm/"scratch/temp.sam").write_text("disposable")
                (arm/"scratch/nuc.csv").write_text("final")
                row["results"][name] = {"status":"failed","podman_stage":stage,
                                         "terminal_container_id":cid,"error":"exit"}
                (arm/"execution.json").write_text(json.dumps(row["results"][name]))
            (folder/"matrix.json").write_text(json.dumps(row))
            with patch.object(old,"existing_case",return_value=row):
                self.assertEqual(old.prune_case(root,row,{}, {},dead=lambda _:False),0)
                self.assertEqual(old.prune_case(root,row,{}, {},dead=lambda _:True),1)
            self.assertFalse((folder/"dead/scratch").exists())
            self.assertTrue((folder/"unknown/scratch").exists())
            self.assertEqual((folder/"dead/nuc.csv").read_text(),"final")
