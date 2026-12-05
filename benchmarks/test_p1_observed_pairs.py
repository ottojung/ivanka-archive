import unittest
from unittest.mock import patch
from benchmarks.expanded import p1_observed_pairs as p


class ObservedPairs(unittest.TestCase):
    def arm(self,score,rss=None,status="success"):
        a={"score":score,"status":status}
        if rss is not None:a.update(peak_sampled_rss_bytes=rss,ram_origin="whole_container_sampled_rss_bytes")
        return a

    def test_pairs_and_complete_ram_only(self):
        a=self.arm
        rows=[
            {"id":"gain","results":{"ivanka":a(90,50),"iva":a(80,80),"abyss":a(90,70)}},
            {"id":"loss","results":{"ivanka":a(0,40),"iva":a(5,30)}},
            {"id":"tie","results":{"ivanka":a(0,20),"iva":a(0,40),"abyss":a(None,status="failed")}},
            {"id":"pending","results":{"iva":a(100,5)}},
        ]
        with patch.object(p,"covered_arm",side_effect=lambda a,c:a):
            out=p.observed_pairs(rows,["iva","abyss","spades"])
            self.assertFalse(out["qualification_claim"])
            iva=out["comparisons"]["iva"]
            self.assertEqual(iva["covered"]["pairs"],3)
            self.assertEqual(iva["covered"]["psi"]["ties"],1)
            self.assertEqual(iva["covered"]["largest_observed_losses"],[{"case":"loss","difference":-5}])
            self.assertEqual(iva["ram"]["pairs"],0)
            self.assertEqual(out["comparisons"]["spades"]["covered"]["status"],"no_comparable_pairs")
            out=p.observed_pairs(rows,["iva","abyss"])
            self.assertEqual(out["comparisons"]["iva"]["ram"]["pairs"],1)
            self.assertEqual(out["comparisons"]["iva"]["ram"]["largest_observed_gains"],[{"case":"gain","difference":30}])
            with self.assertRaisesRegex(ValueError,"duplicate"):
                p.observed_pairs([rows[0],rows[0]],["iva"])

    def test_incomplete_subset_never_implies_qualification(self):
        d=p.describe([("a",3),("b",2),("c",-1)],alignment=True)
        self.assertEqual(d["status"],"positive_on_observed_subset")
        self.assertEqual(d["psi"]["gains"],2)
        self.assertEqual(d["psi"]["losses"],1)
