"""Archive only a sealed, released, canonical remap preliminary table."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks import compressed_tables as codec
from assembler_bench import px_cohort_scheduler as sched
from assembler_bench import px_retention, remap_runner
from assembler_bench import px_ram_semantics as ram
from assembler_bench import remap_preliminary_archive as archive
from assembler_bench.remap_pilot_controller import RETENTION_SCHEMA
from fail_closed_guard import lease, resource_pool


class RemapPreliminaryArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.arm = {"tool_id":sched.REMAP_TOOL_ID,"cohort":"physical","alias":"R002",
                    "source_commit":"a"*40,"image_sha256":remap_runner.IMAGE_ID,
                    "manifest_sha256":"b"*64,"input_sha256":{"R1":"c"*64,"R2":"d"*64}}
        run_id = "remap-real-20261130t000000z-pxremap-r002-01234567"
        self.attempt = self.root/"remap/attempts"/("R002-20261130T000000Z-"+run_id)
        self.attempt.mkdir(parents=True)
        self.table = self.attempt/"prelim.csv"
        self.final = self.attempt/"conseq.csv"
        self.final.write_text("consensus")
        logs = self.attempt/"logs"
        logs.mkdir()
        self.log = logs/"launcher.stderr.log"
        self.log.write_text("observed execution")
        self.cid = "f"*64
        self.teardown = {"cid":self.cid,"container_removed":True,"fresh_absence_check":True}
        guard = {"bound_cid":self.cid,"observation_ended":True,"teardown":self.teardown,
                 "unmount_proof":{"pilot_container_id":self.cid,"unmount_verified":True,
                                  "fresh_absence_check":True}}
        meta = {"method":"physical","qualification_claim":"NONE"}
        self.score = self.attempt/"posthoc-score.json"
        self.score.write_text(json.dumps(dict(meta,score=10.0)))
        self.receipt = {"schema":remap_runner.RECEIPT_SCHEMA,"alias":"R002",
                        "run_id":run_id,"cohort":"real","status":"measured",
                        "qualification_claim":"NONE","de_novo":False,
                        "inputs":{"canonical_manifest_sha256":self.arm["manifest_sha256"],
                                  "read_sha256":self.arm["input_sha256"]},
                        "image":{"id":remap_runner.IMAGE_ID,"digest":remap_runner.IMAGE_DIGEST},
                        "source":{"commit":self.arm["source_commit"]},"guard_receipt":guard,
                        "resource":{"bound_cid":self.cid,"observation_ended":True,
                                    "guard_receipt":guard,"samples":2,"peak_rss_bytes":1024,
                                    ram.METHOD_KEY:ram.COMPARABLE_METHOD,
                                    ram.VERSION_KEY:ram.COMPARABLE_METHOD_VERSION,
                                    ram.SCOPE_KEY:ram.COMPARABLE_SCOPE},
                        "score":10.0,"outputs":{"conseq_csv_sha256":sched.sha256_file(self.final),
                                  "final_max_path_retained":str(self.final),"posthoc_scoring":meta}}
        self.receipt["receipt_sha256"] = remap_runner.digest(self.receipt)
        blob = json.dumps(self.receipt).encode()
        self.original = self.attempt/"receipt.json"
        self.original.write_bytes(blob)
        self.canonical = sched.publish_immutable_remap_receipt(self.root,"R002",blob)
        self.manifest = self.attempt/"retention.json"
        self.manifest.write_text(json.dumps({"schema":RETENTION_SCHEMA,"attempt_dir":str(self.attempt),
            "receipt_sha256":sched.sha256_file(self.original),"retained":True,
            "logs":{self.log.name:sched.sha256_file(self.log)},"missing_logs":{},
            "log_integrity_failure":{}}))
        with patch.object(px_retention,"_observed_dead",return_value=True):
            self.assertIsNotNone(px_retention.retire_published_remap(
                self.root,self.arm,self.attempt,self.receipt))
        # Emulate a historical run made before default-deny retention.
        self.table.write_bytes(b"position,depth\n"+b"1,12345\n"*200000)
        self.seal = self.attempt/"terminal_evidence.json"
        lease.acquire(self.root,"pilot","pilot",cid=self.cid)
        lease.release(self.root,"pilot",cid=self.cid,proof=self.teardown)
        self.locks = self.root/"state/parallel-arm-locks"
        self.locks.mkdir(parents=True)
        (self.root/"state/parallel-claims").mkdir()

    def sweep(self,apply=True,dead=lambda *_:True):
        rows=[]
        archive.sweep(self.root,[self.arm],apply=apply,dead=dead,
                      emit=lambda line:rows.append(json.loads(line)))
        return rows

    def test_shrink_and_immutable_receipt_and_log(self):
        expected = codec.logical_digest(self.table)
        files = (self.canonical,self.original,self.seal,self.log,self.final,self.score,self.manifest)
        before = [f.read_bytes() for f in files]
        dry = self.sweep(apply=False)
        self.assertEqual(dry[0]["state"],"planned")
        self.assertTrue(self.table.is_file())
        rows = self.sweep()
        self.assertEqual(rows[-2]["state"],"archived")
        self.assertGreater(rows[-2]["bytes_saved"],0)
        self.assertEqual(codec.logical_digest(self.table),expected)
        self.assertFalse(self.table.exists())
        self.assertEqual([f.read_bytes() for f in files],before)
        self.assertEqual(self.sweep()[-1]["candidates"],0)

    def test_live_or_rebound_lease_and_claim_refuse(self):
        self.assertEqual(self.sweep(dead=lambda *_:False)[0]["state"],"refused")
        lease.acquire(self.root,"pilot","pilot",cid=self.cid)
        self.assertEqual(self.sweep()[0]["state"],"refused")
        lease.release(self.root,"pilot",cid=self.cid,proof=self.teardown)
        claim = resource_pool._path(self.root,"px:"+sched.receipt_id(self.arm))
        claim.write_text("{}")
        self.assertEqual(self.sweep()[0]["state"],"refused")
        claim.unlink()
        lock = self.locks/(hashlib.sha256(("px:"+sched.receipt_id(self.arm)).encode()).hexdigest()+".lock")
        with resource_pool.locked(lock):
            self.assertEqual(self.sweep()[0]["state"],"refused")
        self.assertTrue(self.table.is_file())

    def test_tampered_seal_log_and_final_refuse(self):
        for path in (self.seal,self.log,self.final):
            content = path.read_bytes()
            path.write_bytes(b"tampered")
            self.assertEqual(self.sweep()[0]["state"],"refused")
            self.assertTrue(self.table.is_file())
            path.write_bytes(content)
