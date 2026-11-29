"""Nonqualifying candidate boundary must fail closed."""
import copy
import unittest
from pathlib import Path

from assembler_bench.exploratory_policy import checked, eligible

PATH = Path(__file__).parent / "assembler_bench/exploratory_candidates.json"


class TestExplorerRegistry(unittest.TestCase):
    def setUp(self):
        self.current = checked(PATH)

    def mutate(self, tmp_path, change):
        import json
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temp:
            target = Path(temp) / "candidates.json"
            data = copy.deepcopy(self.current)
            change(data)
            target.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                checked(target)

    def test_all_ten_source_pinned_but_unbuilt_and_nonqualifying(self):
        self.assertEqual(len(self.current["candidates"]), 10)
        self.assertTrue(all(x["status"] == "source-pinned"
                            and len(x["source_commit"]) == 40
                            and x["image_sha256"] is None
                            for x in self.current["candidates"]))
        self.assertTrue(all(not eligible(self.current, x["id"])
                            for x in self.current["candidates"]))

    def test_blocked_originals_retained_with_auditable_replacements(self):
        active = {x["id"]: x for x in self.current["candidates"]}
        self.assertEqual(set(active) & {"vicuna", "pehaplo"}, set())
        self.assertEqual(active["soapdenovo2"]["source_license"], "GPL-3.0")
        self.assertEqual(active["fermi-lite"]["source_license"], "MIT")
        blocked = {x["id"]: x for x in self.current["blocked_original_candidates"]}
        self.assertEqual(set(blocked), {"vicuna", "pehaplo"})
        self.assertEqual(blocked["vicuna"]["replacement"], "soapdenovo2")
        self.assertEqual(blocked["pehaplo"]["replacement"], "fermi-lite")
        self.assertTrue(all(x["qualifying"] is False and x["not_qualifying"] is True for x in blocked.values()))
        self.mutate(PATH, lambda d: d.pop("blocked_original_candidates"))
        self.mutate(PATH, lambda d: d["blocked_original_candidates"][0].update(
            status="image-pinned"))
        self.mutate(PATH, lambda d: d["candidates"][6].update(
            source_license="unknown"))
        self.mutate(PATH, lambda d: d["candidates"][7].update(
            image_sha256="0" * 64, status="pilot"))

    def test_dedicated_fork_branch_pins_are_independent_from_tool_pins(self):
        branches = self.current["adapter_branch_commits"]
        self.assertEqual(set(branches),
                         {x["id"] for x in self.current["candidates"]})
        self.assertEqual(sum(x is not None for x in branches.values()), 10)
        self.assertEqual(len(branches["soapdenovo2"]), 40)
        self.assertEqual(len(branches["fermi-lite"]), 40)
        self.assertEqual(len(self.current["adapter_baseline_commit"]), 40)
        self.assertNotEqual(branches["minia"],
                            next(x["source_commit"] for x in
                                 self.current["candidates"] if x["id"] == "minia"))
        self.mutate(PATH, lambda d: d.pop("adapter_branch_commits"))
        self.mutate(PATH, lambda d: d["adapter_branch_commits"].update(
            minia="not-a-commit"))
        self.mutate(PATH, lambda d: d["adapter_branch_commits"].update(
            minia=None))

    def test_must_not_add_to_original_qualifiers(self):
        self.mutate(PATH, lambda d: d["baseline_assemblers"].append("skesa"))
        self.mutate(PATH, lambda d: d.update(qualifying=True))
        self.mutate(PATH, lambda d: d["candidates"][0].update(qualifying=True))

    def accept_mutant(self, change):
        import json
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temp:
            target = Path(temp) / "candidates.json"
            data = copy.deepcopy(self.current)
            change(data)
            target.write_text(json.dumps(data))
            self.assertEqual(checked(target)["schema"],
                             "ivanka.exploratory.assemblers.v1")

    def test_legacy_incremental_ceiling_field_is_accepted_and_ignored(self):
        # Historical registries (including the live 20 GiB one) are accepted
        # byte-for-byte; the obsolete field is never enforced or rewritten.
        for value in (9 * 1024**3, 20 * 1024**3, 0, 999 * 1024**3):
            with self.subTest(value=value):
                self.accept_mutant(lambda d, v=value: d["policy"].update(
                    total_incremental_storage_bytes=v))
        self.assertNotIn("total_incremental_storage_bytes",
                         self.current["policy"])

    def test_current_registry_has_no_incremental_ceiling(self):
        self.assertNotIn("total_incremental_storage_bytes",
                         self.current["policy"])
        self.assertEqual(self.current["policy"]["max_container_wall_seconds"],
                         2400)

    def test_reject_unpinned_execution_or_unsafe_limits(self):
        self.mutate(PATH, lambda d: d["candidates"][0].update(status="pilot"))
        self.mutate(PATH, lambda d: d["candidates"][0].update(status="proposed"))
        self.mutate(PATH, lambda d: d["policy"].update(max_concurrent_exploratory_workers=2))

    def test_preserved_resource_policy_fields_fail_closed(self):
        import json
        from tempfile import TemporaryDirectory
        # With the PX storage ceiling removed, checked() is the only guard on
        # the reserve, wall clock, sampled RSS and frozen-manifest pin. The
        # focused suite only mutation-tested one_worker, so a regression that
        # weakened any other bound could pass unnoticed. Require rejection
        # when each preserved field is altered or dropped. checked() validates
        # the manifest pin's SHA64 form; the exact digest is fixed by the
        # assertion above, so a different pinned value cannot pass silently.
        policy = self.current["policy"]
        self.assertEqual(policy["max_container_wall_seconds"], 2400)
        self.assertEqual(policy["max_sampled_process_tree_rss_bytes"],
                         4_000_000_000)
        self.assertEqual(policy["frozen_seven_manifest_sha256"],
                         "9db6e1b569b17aed8b7e96abea495b09374e609478834371e"
                         "2943b16df36884f")
        for field, weakened in (
                ("max_container_wall_seconds", 3000),
                ("max_sampled_process_tree_rss_bytes", 5_000_000_000),
                ("frozen_seven_manifest_sha256", "0" * 40)):
            with self.subTest(field=field, kind="altered"):
                self.mutate(PATH, lambda d, f=field, v=weakened:
                            d["policy"].update({f: v}))
            with self.subTest(field=field, kind="dropped"):
                with TemporaryDirectory() as temp:
                    target = Path(temp) / "candidates.json"
                    data = copy.deepcopy(self.current)
                    data["policy"].pop(field)
                    target.write_text(json.dumps(data))
                    # A missing required field may raise KeyError before
                    # checked() reaches its explicit ValueError.
                    with self.assertRaises((ValueError, KeyError)):
                        checked(target)

    def test_reject_duplicate_or_replacement(self):
        self.mutate(PATH, lambda d: d["candidates"][0].update(id="iva"))
        self.mutate(PATH, lambda d: d["candidates"][0].update(id=d["candidates"][1]["id"]))


if __name__ == "__main__":
    unittest.main()
