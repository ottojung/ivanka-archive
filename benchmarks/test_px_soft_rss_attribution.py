"""Hermetic tests for external soft-RSS SIGTERM attribution."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from assembler_bench import px_soft_rss_attribution as attr

COMMAND = "a" * 64
CID = "b" * 64
IMAGE = "c" * 64
START = 1_795_972_642.0
END = 1_795_973_846.318447
GUARD_UTC = 1_795_973_844.8013463
RSS = 3_713_654_784


class SoftRssAttributionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.guard_log = self.root / "guard.jsonl"
        self.watchdog = self.root / "watchdog.jsonl"
        self.run = self.root / "run.json"
        self.log = self.root / "run.log"
        self.timing = self.root / "timing.json"
        self.receipt = self.root / "receipt.json"
        self.log.write_bytes(b"terminal runner log\n")
        log_sha = hashlib.sha256(self.log.read_bytes()).hexdigest()
        guard_event = {
            "schema": attr.GUARD_EVENT_SCHEMA,
            "observed_utc": GUARD_UTC,
            "pid": 2_225_320,
            "command_sha256": COMMAND,
            "rss_tree_bytes": RSS,
            "soft_trip_bytes": attr.SOFT_TRIP,
            "memory_max_bytes": attr.HARD_LIMIT,
            "action": "SIGTERM",
        }
        self.guard_log.write_text(json.dumps(guard_event) + "\n")
        self.watchdog.write_text("")
        self.run.write_text(json.dumps({
            "bound_cid": CID,
            "status": "failed",
            "exit_code": 241,
            "log_sha256": log_sha,
            "recorded_utc": END,
            "guard_result": {
                "kernel_enforcement": False,
                "natural_exit": {"returncode": 241},
                "identity_observation": {"observed": {"pid": 2_225_318}},
            },
        }) + "\n")
        self.timing.write_text(json.dumps({
            "exit_code": -15, "seconds": END - START}) + "\n")
        self.receipt.write_text(json.dumps({
            "schema": attr.CASE_RECEIPT_SCHEMA, "alias": "PX-R002",
            "image_sha256": IMAGE, "attempt": 2, "outcome": "failure",
            "terminal": True, "failure_reason": "error",
            "runner_receipt_sha256": log_sha}) + "\n")
        self.args = dict(
            guard_log=self.guard_log, watchdog_evidence=self.watchdog,
            run_report=self.run, runner_log=self.log, timing=self.timing,
            receipt=self.receipt, expected_alias="PX-R002",
            expected_image=IMAGE, expected_attempt=2,
            expected_guard_pid=2_225_320,
            expected_command_sha256=COMMAND)

    def test_exact_attribution(self):
        result = attr.attribute(**self.args)
        self.assertEqual(result["classification"], "external_soft_rss_sigterm")
        self.assertEqual(result["rss_tree_bytes"], RSS)
        self.assertEqual(result["over_soft_trip_bytes"], RSS - attr.SOFT_TRIP)
        self.assertTrue(result["at_or_below_hard_limit"])
        self.assertTrue(result["new_guard_quiet"])
        self.assertTrue(result["no_disk_event"])

    def test_ambiguous_event_fails_closed(self):
        self.guard_log.write_text(
            self.guard_log.read_text() + self.guard_log.read_text())
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            attr.attribute(**self.args)

    def test_above_hard_limit_fails_closed(self):
        rows = [json.loads(self.guard_log.read_text())]
        rows[0]["rss_tree_bytes"] = attr.HARD_LIMIT + 1
        self.guard_log.write_text(json.dumps(rows[0]) + "\n")
        with self.assertRaisesRegex(ValueError, "ambiguous or missing"):
            attr.attribute(**self.args)

    def test_new_guard_event_fails_closed(self):
        self.watchdog.write_text(json.dumps({
            "schema": attr.WATCHDOG_SCHEMA, "cid": CID,
            "at_utc": GUARD_UTC, "action": "teardown",
            "reason": "rss_limit"}) + "\n")
        with self.assertRaisesRegex(ValueError, "new guard event"):
            attr.attribute(**self.args)

    def test_wrong_command_hash_fails_closed(self):
        args = dict(self.args, expected_command_sha256="d" * 64)
        with self.assertRaisesRegex(ValueError, "ambiguous or missing"):
            attr.attribute(**args)

    def test_receipt_drift_fails_closed(self):
        args = dict(self.args, expected_receipt_sha256="e" * 64)
        with self.assertRaisesRegex(ValueError, "receipt digest drift"):
            attr.attribute(**args)

    def test_disk_event_fails_closed(self):
        case = json.loads(self.receipt.read_text())
        case["failure_reason"] = "disk_stop"
        self.receipt.write_text(json.dumps(case) + "\n")
        with self.assertRaisesRegex(ValueError, "disk event"):
            attr.attribute(**self.args)


if __name__ == "__main__":
    unittest.main()
