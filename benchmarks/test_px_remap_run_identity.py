"""Ensure scheduler-generated remap identities satisfy the real plan parser."""
import unittest

from assembler_bench import px_remap_dispatch, remap_runner


class RunIdentityTest(unittest.TestCase):
    def test_generated_identity_matches_canonical_plan(self):
        for alias, cohort in (("R002", "real"), ("H001", "synthetic")):
            with self.subTest(alias=alias):
                stamp, token, run_id = px_remap_dispatch._run_identity(alias, 1796025000)
                self.assertIsNotNone(remap_runner.RUN_ID.fullmatch(run_id))
                self.assertEqual(run_id, f"remap-{cohort}-{stamp.lower()}-{token}")
                self.assertIn(alias.lower(), token)
