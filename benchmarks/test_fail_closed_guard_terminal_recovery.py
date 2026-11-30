"""Regressions for explicit terminal outcomes and one-shot STOP recovery.

Every probe uses a temporary root, a synthetic STOP sentinel and a private
worker lock.  No live service, STOP, lease, receipt, checkpoint, frozen case or
benchmark is touched.  The failure shapes are the two real observed liveness
failures: 0454 (wrapper pre-created OUT, launcher refused it) and 053230
(helper copy terminal failure after reconciliation left an idle reservation).
"""
import fcntl
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from fail_closed_guard import lease, terminal
from fail_closed_guard.errors import GuardExceeded

OWNER = "agent-ebjGy-terminal-owner"
CID = "a" * 64


class TerminalRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="guard-terminal-")
        self.root = Path(self.tmp.name)
        self.stop = self.root / "STOP"
        self.stop.write_text(OWNER + "\n")
        self.slot = "p1-integrated-0454"
        self.record = terminal.terminal(
            OWNER, self.slot, "failure", reason="precreated_output",
            evidence={"launcher_log": "b" * 64})
        _, self.bound = terminal.write_terminal(self.root, self.record)

    def tearDown(self):
        self.tmp.cleanup()

    def audits(self):
        return [event for event in lease.events(self.root)
                if event.get("event") == terminal.AUDIT_EVENT]

    def test_failure_terminal_retires_idle_stop_with_backup_and_audit(self):
        audit = terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertFalse(self.stop.exists())
        self.assertEqual(audit["outcome"], "failure")
        self.assertEqual(audit["reason"], "precreated_output")
        self.assertEqual(audit["terminal_sha256"], self.bound)
        self.assertEqual(audit["owner"], OWNER)
        backup = Path(audit["backup"])
        self.assertTrue(backup.is_file())
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        self.assertEqual(backup.read_text(), OWNER + "\n")
        self.assertEqual(len(self.audits()), 1)
        # No lease was ever active, so no lease state was invented.
        self.assertEqual(lease.latest(lease.events(self.root)), {})

    def test_success_terminal_records_explicit_outcome(self):
        slot = "p1-integrated-success"
        record = terminal.terminal(OWNER, slot, "success")
        _, bound = terminal.write_terminal(self.root, record)
        audit = terminal.recover(self.root, owner=OWNER, slot=slot)
        self.assertEqual(audit["outcome"], "success")
        self.assertIsNone(audit["reason"])
        self.assertEqual(audit["terminal_sha256"], bound)

    def test_active_lease_fails_closed_and_preserves_stop(self):
        lease.acquire(self.root, "build-1", "build", cid=CID, owner=OWNER)
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(caught.exception.reason, "lease_active")
        self.assertTrue(self.stop.is_file())
        self.assertEqual(self.audits(), [])
        self.assertEqual(
            lease.latest(lease.events(self.root))["build-1"]["state"], "active")

    def test_busy_lock_fails_closed_and_preserves_stop(self):
        lock = self.root / ".global-worker.lock"
        with lock.open("a+") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            with self.assertRaises(GuardExceeded) as caught:
                terminal.recover(self.root, owner=OWNER, slot=self.slot)
            fcntl.flock(held.fileno(), fcntl.LOCK_UN)
        self.assertEqual(caught.exception.reason, "reservation_lock_busy")
        self.assertTrue(self.stop.is_file())
        self.assertEqual(self.audits(), [])

    def test_foreign_owner_fails_closed(self):
        self.stop.write_text("someone-else\n")
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(caught.exception.reason, "stop_owner_unauthorized")
        self.assertTrue(self.stop.is_file())

    def test_absent_and_symlink_stop_fail_closed(self):
        self.stop.unlink()
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(caught.exception.reason, "stop_absent")
        target = self.root / "elsewhere"
        target.write_text(OWNER + "\n")
        self.stop.symlink_to(target)
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(caught.exception.reason, "stop_absent")

    def test_terminal_owner_mismatch_fails_closed(self):
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner="intruder", slot=self.slot)
        self.assertEqual(caught.exception.reason, "terminal_owner_mismatch")
        self.assertTrue(self.stop.is_file())

    def test_malformed_terminal_record_fails_closed(self):
        path = terminal.record_path(self.root, self.slot)
        data = json.loads(path.read_bytes())
        # Structurally valid but not the bytes that were durably recorded.
        data["evidence"]["launcher_log"] = "c" * 64
        path.write_text(json.dumps(data, sort_keys=True) + "\n")
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(caught.exception.reason, "terminal_record_tampered")
        self.assertTrue(self.stop.is_file())

    def test_missing_terminal_fails_closed(self):
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot="never-recorded")
        self.assertEqual(caught.exception.reason, "terminal_unavailable")
        self.assertTrue(self.stop.is_file())

    def test_corrupt_journal_fails_closed(self):
        (self.root / ".worker-lease.jsonl").write_text("not-json\n")
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(caught.exception.reason, "journal_unreadable")
        self.assertTrue(self.stop.is_file())

    def test_backup_collision_fails_closed(self):
        backup = self.root / ("STOP.terminal-" + self.bound[:16] + ".bak")
        backup.write_text("do not overwrite\n")
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(caught.exception.reason, "backup_exists")
        self.assertTrue(self.stop.is_file())
        self.assertEqual(backup.read_text(), "do not overwrite\n")
        self.assertEqual(self.audits(), [])

    def test_replay_is_idempotent(self):
        first = terminal.recover(self.root, owner=OWNER, slot=self.slot)
        second = terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(first, second)
        self.assertEqual(len(self.audits()), 1)

    def test_rearm_after_same_terminal_fails_closed(self):
        terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.stop.write_text(OWNER + "\n")
        with self.assertRaises(GuardExceeded) as caught:
            terminal.recover(self.root, owner=OWNER, slot=self.slot)
        self.assertEqual(caught.exception.reason, "terminal_recovery_ambiguous")
        self.assertTrue(self.stop.is_file())
        self.assertEqual(len(self.audits()), 1)

    def test_terminal_record_replay_and_conflict(self):
        path, bound = terminal.write_terminal(self.root, self.record)
        self.assertEqual(bound, self.bound)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        other = terminal.terminal(OWNER, self.slot, "failure",
                                  reason="helper_copy")
        with self.assertRaises(GuardExceeded) as caught:
            terminal.write_terminal(self.root, other)
        self.assertEqual(caught.exception.reason, "terminal_record_conflict")

    def test_invalid_terminal_records_are_refused(self):
        with self.assertRaises(GuardExceeded):
            terminal.terminal(OWNER, self.slot, "failure")
        with self.assertRaises(GuardExceeded):
            terminal.terminal(OWNER, self.slot, "success", reason="failure")
        with self.assertRaises(GuardExceeded):
            terminal.terminal(OWNER, "../escape", "failure", reason="bad")
        with self.assertRaises(GuardExceeded):
            terminal.terminal(OWNER, self.slot, "failure", reason="bad",
                              evidence={"log": "not-a-digest"})

    def test_precreated_output_fails_closed_and_fresh_path_is_not_created(self):
        used = self.root / "results-0454"
        used.mkdir()
        with self.assertRaises(GuardExceeded) as caught:
            terminal.require_fresh_output(used)
        self.assertEqual(caught.exception.reason, "output_exists")
        fresh = self.root / "results-fresh"
        self.assertEqual(terminal.require_fresh_output(fresh), fresh)
        self.assertFalse(fresh.exists())


if __name__ == "__main__":
    unittest.main()
