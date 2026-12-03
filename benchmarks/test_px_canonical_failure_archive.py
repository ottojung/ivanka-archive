import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks.assembler_bench import px_canonical_failure_archive as a
from benchmarks.assembler_bench import px_attempt_retention as p
from benchmarks import compressed_tables as codec


class CanonicalArchiveTests(unittest.TestCase):
    def test_proven_lossless_only_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/"state/parallel-arm-locks").mkdir(parents=True)
            (root/"state/parallel-claims").mkdir()
            (root/".global-worker.lock").touch()
            (root/"receipts").mkdir()
            name = "minia-physical-PX-R001.json"
            receipt_path = root/"receipts"/name
            receipt = {"outcome":"failure","failure_reason":"disk_stop"}
            receipt_path.write_text(json.dumps(receipt))
            out = root/"outputs/minia-PX-R001"
            scratch = out/"scratch"
            scratch.mkdir(parents=True)
            source_file = scratch/"trimmed1.fastq"
            source_file.write_bytes(b"ACGT\n"*100000)
            original = p._sha(source_file)
            final = scratch/"conseq.csv"
            final.write_text("scientific final unchanged")
            source = {"receipt":p._sha(receipt_path),"launcher_container_id":"a"*64,
                      "launcher_report":"b"*64,"launcher_log":"c"*64,"released_lease":"d"*64}
            review_path = root/"review.json"
            review_path.write_text(json.dumps({"schema":"ivanka.px.canonical-infrastructure-review.v1",
                "approved":True,"reviewer":"fixture-independent-reviewer",
                "module_sha256":p._sha(Path(a.__file__).resolve()),
                "retention_sha256":p._sha(Path(p.__file__).resolve()),
                "receipts":{name:source["receipt"]}}))
            with patch.object(a,"bind",return_value=(receipt,out,"a"*64,source)), \
                 patch.object(p,"_reports",return_value={}), \
                 patch.object(p,"_leases",return_value={}):
                plan = a.run_one(root,name)
                self.assertGreater(plan["allocated_bytes"],0)
                self.assertTrue(source_file.exists())
                with self.assertRaisesRegex(ValueError,"requires independent review"):
                    a.run_one(root,name,apply=True,dead=lambda *_:True)
                with self.assertRaisesRegex(ValueError,"absence not proven"):
                    a.run_one(root,name,apply=True,review_path=review_path,dead=lambda *_:False)
                result = a.run_one(root,name,apply=True,review_path=review_path,dead=lambda *_:True)
                self.assertGreater(result["reclaimed_bytes"],0)
                self.assertFalse(source_file.exists())
                self.assertEqual(codec.logical_digest(source_file,format=codec.SCRATCH_FORMAT)[0],original)
                self.assertEqual(final.read_text(),"scientific final unchanged")
                self.assertEqual(receipt_path.read_text(),json.dumps(receipt))
                self.assertEqual(a.run_one(root,name,apply=True,review_path=review_path,
                                           dead=lambda *_:True)["reclaimed_bytes"],0)
                claim = a.resource_pool._path(root,"px:"+Path(name).stem)
                claim.write_text("{}")
                with self.assertRaisesRegex(ValueError,"active claim"):
                    a.run_one(root,name,apply=True,review_path=review_path,dead=lambda *_:True)

    def test_review_binds_exact_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            review = root/"review.json"
            review.write_text(json.dumps({"schema":"ivanka.px.canonical-infrastructure-review.v1",
                "approved":True,"reviewer":"fixture","module_sha256":p._sha(Path(a.__file__).resolve()),
                "retention_sha256":p._sha(Path(p.__file__).resolve()),"receipts":{"a.json":"a"*64}}))
            self.assertEqual(a.review(review,"a.json","a"*64),p._sha(review))
            with self.assertRaisesRegex(ValueError,"independent review"):
                a.review(review,"a.json","b"*64)
