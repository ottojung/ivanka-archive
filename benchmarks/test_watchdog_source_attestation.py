"""Tests for read-only service attestation using only synthetic metadata."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import watchdog_source_attestation as audit


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / "src"
        modules = self.src / "benchmarks/fail_closed_guard"
        modules.mkdir(parents=True)
        for n in audit.MODULES:
            (modules / n).write_text(n)
        self.runs = [self.root / "persist", self.root / "live"]
        for p in self.runs:
            p.write_text("export WATCHDOG_CODE=" + str(self.src) + "\n")
        self.beat = {
            "schema": "ivanka.watchdog-alive.v1",
            "pid": 42,
            "at_utc": 100,
            "fingerprint": [10, 7],
            "graphroot": "/store",
            "cmdline_sha": "abc",
        }
        (self.root / ".watchdog-alive.json").write_text(json.dumps(self.beat))
        self.row = {
            "fingerprint": [10, 7],
            "state": "S",
            "code": str(self.src),
            "pythonpath": [str(self.src), str(self.src / "benchmarks")],
            "cmdline": [b"python", b"-m", b"fail_closed_guard.watchdog_cli"],
            "cmdline_sha": "abc",
        }
        self.expected = {
            "head": "abc",
            "actual_source": str(self.src),
            "graphroot": "/store",
            "source_hashes": {n: audit.sha(modules / n) for n in audit.MODULES},
        }

    def check(self, rows=None, dirty=False, clock=101, expected=None):
        rows = rows or [self.row, self.row]
        with (
            patch.object(audit, "process", side_effect=rows),
            patch.object(
                audit,
                "git",
                side_effect=lambda src, *args: (
                    "abc" if args[0] == "rev-parse" else (" M x" if dirty else "")
                ),
            ),
        ):
            return audit.audit(
                root=self.root,
                proc=self.root,
                runfiles=self.runs,
                expected=expected or self.expected,
                clock=lambda: clock,
            )

    def test_clean_exact_match(self):
        self.assertTrue(self.check()["ok"])

    def test_dirty_checkout(self):
        self.assertIn("tracked_source_dirty", self.check(dirty=True)["reasons"])

    def test_heartbeat_stale(self):
        self.assertIn("heartbeat_not_fresh", self.check(clock=116)["reasons"])

    def test_pid_reuse(self):
        changed = dict(self.row, fingerprint=[11, 7])
        self.assertIn(
            "heartbeat_process_identity_mismatch",
            self.check([changed, changed])["reasons"],
        )

    def test_invalid_expected_contract(self):
        self.assertIn(
            "observation_unavailable:ValueError",
            self.check(expected=["invalid"])["reasons"],
        )

    def test_invalid_heartbeat(self):
        (self.root / ".watchdog-alive.json").write_text("[]")
        self.assertIn("observation_unavailable:ValueError", self.check()["reasons"])

    def test_changed_command(self):
        changed = dict(self.row, cmdline_sha="def")
        self.assertIn(
            "heartbeat_command_identity_mismatch",
            self.check([changed, changed])["reasons"],
        )

    def test_zombie(self):
        changed = dict(self.row, state="Z")
        self.assertIn("exited_process", self.check([changed, changed])["reasons"])

    def test_source_drift(self):
        (self.src / "benchmarks/fail_closed_guard/tree.py").write_text("changed")
        self.assertIn("expected_source_hashes_mismatch", self.check()["reasons"])

    def test_actual_path_not_config(self):
        for p in self.runs:
            p.write_text("export WATCHDOG_CODE=/other\n")
        self.assertIn("configured_source_mismatch", self.check()["reasons"])

    def test_process_changed_during_check(self):
        self.assertIn(
            "process_changed_during_audit",
            self.check([self.row, dict(self.row, state="X")])["reasons"],
        )

    def test_runfiles_differ(self):
        self.runs[0].write_text("wrong")
        self.assertIn("runfile_mismatch", self.check()["reasons"])

    def test_pythonpath_mismatch(self):
        changed = dict(self.row, pythonpath=["/other"])
        self.assertIn("pythonpath_mismatch", self.check([changed, changed])["reasons"])


if __name__ == "__main__":
    unittest.main()
