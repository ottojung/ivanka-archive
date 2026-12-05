import unittest
from unittest.mock import Mock
from benchmarks.expanded import p1_selected_evidence_audit as a


class EvidenceAudit(unittest.TestCase):
    def fixture(self):
        chosen={"parent":"p","case":"c","plan_sha256":"plan","input_sha256":"reads",
                "candidate_sha256":{"hidden-truth/haplotypes.fasta":"truth"},
                "candidate_manifest_sha256":"manifest","candidate_root":"/data"}
        witness={"case":"c","tool":"ivanka","image_sha256":"image","case_sha256":"case",
                 "terminal_sha256":"terminal","evidence_root":"/evidence/c",
                 "plan_sha256":"plan","input_sha256":"reads","sha256":chosen["candidate_sha256"],
                 "candidate_manifest_sha256":"manifest","output_sha256":"output","truths":["truth"]}
        record={**witness,"parent":"p","image":"image","source_commit":"source",
                "status":"verified","candidate_sha256":chosen["candidate_sha256"],
                "admission":{"pass":True,"truths":["truth"]}}
        return chosen,witness,record

    def test_exact_source_replayed(self):
        chosen,witness,row=self.fixture()
        verify=Mock(return_value={"evidence_root":"/evidence/c","status":"verified"})
        assess=Mock(return_value=row["admission"])
        result=a.verify_witness(chosen,witness,[row],verify=verify,assess=assess)
        self.assertEqual(result["status"],"verified")
        verify.assert_called_once_with(row,chosen,{"source":"source","image":"image"})
        assess.assert_called_once()
        with self.assertRaisesRegex(ValueError,"alignment differs"):
            a.verify_witness(chosen,witness,[row],verify=verify,assess=Mock(return_value={"pass":False}))

    def test_no_substitution_or_duplicate(self):
        chosen,witness,row=self.fixture()
        self.assertEqual(a.checked_match(chosen,witness,[row,dict(row)]),row)
        for rows in ([],[row,{**row,"source_commit":"other"}],
                     [{**row,"case_sha256":"other"}],[{**row,"status":"failed"}]):
            with self.assertRaisesRegex(ValueError,"absent or ambiguous"):
                a.checked_match(chosen,witness,rows)
        with self.assertRaisesRegex(ValueError,"exact input"):
            a.checked_match({**chosen,"input_sha256":"different"},witness,[row])
