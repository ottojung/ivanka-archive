"""Founder Intent 018: exploratory runtime default CLI/setup path is non-gating."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assembler_bench.exploratory_runtime import cli, setup


class Intent018RuntimeTests(unittest.TestCase):
    def test_setup_prepare_accepts_legacy_zero_reserve(self):
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname) / "root"
            store = Path(dirname) / "store"
            workspace = Path(dirname) / "workspace"
            (store / "store").mkdir(parents=True)
            (store / "run").mkdir(parents=True)
            workspace.mkdir(parents=True)
            root.mkdir(parents=True)
            storage = root / "storage.conf"
            storage.write_text(
                '[storage]\ndriver="overlay"\n'
                'graphroot="%s"\nrunroot="%s"\n' % (store / "store", store / "run"))
            baseline = {
                "schema": "ivanka.exploratory.storage-baseline.v1",
                "root": str(root),
                "image_store": str(store),
                "workspace": str(workspace),
                "base_store_bytes": 0,
                "frozen_manifest_sha256": "f" * 64,
                "active_job": None,
            }
            baseline_path = root / "baseline.json"
            baseline_path.write_text(json.dumps(baseline))
            reg = {
                "storage_baseline_sha256": hashlib.sha256(
                    baseline_path.read_bytes()).hexdigest(),
                "policy": {
                    "dedicated_podman_storage_conf": str(storage),
                    "dedicated_image_store_root": str(store),
                    "frozen_seven_manifest_sha256": "f" * 64,
                    "max_sampled_process_tree_rss_bytes": 4_000_000_000,
                    "max_container_wall_seconds": 2400,
                },
                "candidates": [{"id": "savage-denovo", "status": "source-pinned"}],
            }
            reg_path = root / "registry.json"
            reg_path.write_text(json.dumps(reg))
            with mock.patch.object(setup, "checked", return_value=reg):
                out = setup.prepare(reg_path, baseline_path, "savage-denovo",
                                    "build", ["podman", "build", "."], 0)
            self.assertEqual(out[0], root)

    def test_cli_default_reserve_bytes_is_non_gating(self):
        called = {}

        def fake_operate(registry, baseline, tool, mode, argv, reserve_bytes):
            called["reserve_bytes"] = reserve_bytes
            return {"status": "finished"}

        argv = ["cli", "--registry", "r.json", "--baseline", "b.json",
                "--tool", "savage-denovo", "--mode", "build", "--",
                "podman", "build", "."]
        with mock.patch.object(cli, "operate", fake_operate), \
             mock.patch.object(sys, "argv", argv):
            cli.main()
        self.assertEqual(called["reserve_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
