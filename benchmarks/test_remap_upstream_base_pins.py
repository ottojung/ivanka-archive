"""Pin the diagnostic to the attested unmodified upstream base image."""
import unittest

from assembler_bench import remap_diagnostic as display
from assembler_bench import remap_runner as runner


UPSTREAM_MANIFEST = (
    "sha256:d161883f540f2aa188efac5107fb2797cd351e0268e6c5fb4144de81f1115dda")
UPSTREAM_CONFIG = (
    "e48989b92e8e2bc9574f98437f567c5704575f56d9efe1d9b0211eedd9c53c0d")
IVANKA_OVERLAY = (
    "da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad")


class UpstreamBasePinTests(unittest.TestCase):
    def test_frozen_source_pins_match_upstream_master(self):
        self.assertEqual(runner.SOURCE_COMMIT,
                         "8458f9e5d34c39a6694b1fb6a40e055d7ce89553")
        self.assertEqual(runner.SOURCE_TREE,
                         "4174e1cd850352788f7de5fe6cd66f12fbe27a70")
        self.assertEqual(runner.SAMPLE_PY_SHA256,
                         "8c4e4f130dd0eede5df0adba1c6842afd6ff6731ab64af4188a0b6cb91baf82c")
        self.assertEqual(runner.PROJECTS_JSON_SHA256,
                         "f5a5cfeb99c1b8f5b497cd7f416846b49141640de2a6b4b12293a3307c1790cd")

    def test_image_pins_are_exact_upstream_and_not_ivanka_overlay(self):
        self.assertEqual(runner.IMAGE_ID, UPSTREAM_CONFIG)
        self.assertEqual(runner.IMAGE_DIGEST, UPSTREAM_MANIFEST)
        self.assertNotEqual(runner.IMAGE_ID, IVANKA_OVERLAY)

    def test_public_provenance_points_at_upstream_master(self):
        pending = display.default_roster_entry()
        self.assertEqual(pending["provenance"]["source_branch"], "master")
        self.assertTrue(pending["provenance"]["source_url"].startswith(
            "https://github.com/cfe-lab/MiCall/tree/"))


if __name__ == "__main__":
    unittest.main()
