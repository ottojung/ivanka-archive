import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts import p1_selected_candidate_drain as d


class DrainTests(unittest.TestCase):
    def test_only_unsealed_started_batch_marked(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp).resolve();doc={"owner":"old","batches":[{"cases":["a"]},{"cases":["b"]},{"cases":["c"]}]}
            pin="a"*64
            (r/"lane.json").write_text(json.dumps({"schema":d.q.SCHEMA,"plan_sha256":pin,
                      "owner":"old","qualification_claim":False}))
            (r/"batch-0000").mkdir();(r/"receipt-0000.json").touch()
            (r/"batch-0001").mkdir()
            d.drain_lane(r,doc,pin,{"owner":"transition"})
            self.assertTrue((r/"DRAIN").is_file())
            self.assertTrue((r/"batch-0001/DRAIN").is_file())
            self.assertFalse((r/"batch-0000/DRAIN").exists())
            self.assertFalse((r/"batch-0002").exists())
            (r/"batch-0002").mkdir()
            d.drain_lane(r,doc,pin,{"owner":"transition"})
            self.assertTrue((r/"batch-0002/DRAIN").is_file())

    def test_exact_owner_and_live_claim_prevent_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=Path(tmp);root=r/"lane";root.mkdir()
            worker=r/"worker";claims=worker/"state/parallel-claims";claims.mkdir(parents=True)
            old={"owner":(root,{"owner":"owner","batches":[{"cases":["x"]}]},"pin")}
            with patch.object(d.observer,"terminal_marker",return_value=2),                  patch.object(d.lease,"events",return_value=[]):
                p=claims/"claim.json"
                p.write_text(json.dumps({"lease_owner":"owner-0000-x-other"}))
                self.assertTrue(d.closed(old,worker))
                p.write_text(json.dumps({"lease_owner":"owner-0000-x"}))
                self.assertFalse(d.closed(old,worker))
            with patch.object(d.observer,"terminal_marker",return_value=None):
                self.assertFalse(d.closed(old,worker))
