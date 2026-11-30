"""One-record terminal STOP recovery regressions (no live host mutation)."""
import fcntl
import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from fail_closed_guard import lease, terminal
from fail_closed_guard.errors import GuardExceeded

OWNER = "agent-terminal-owner"
CID = "a" * 64


class TerminalRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="guard-terminal-")
        self.root = Path(self.tmp.name)
        self.stop = self.root / "STOP"
        self.stop.write_text(OWNER + "\n")
        self.record = terminal.arm(self.root, OWNER, slot="p1-0454")
        self.nonce = self.record["nonce"]

    def tearDown(self):
        self.tmp.cleanup()

    def audits(self):
        return [event for event in lease.events(self.root)
                if event.get("event") == terminal.AUDIT_EVENT]

    def finish(self, outcome="failure", reason="precreated_output"):
        terminal.terminal(self.root, self.nonce, outcome, reason=reason)

    def test_arm_keeps_exact_owner_and_creates_one_record(self):
        self.assertEqual(self.stop.read_text().strip(), OWNER)
        files = [p for p in (self.root / "state" / "terminal").glob("*.json")
                 if p.name != "current.json"]
        self.assertEqual(len(files), 1)
        self.assertEqual(json.loads(files[0].read_bytes())["nonce"], self.nonce)
        self.assertEqual(terminal.current(self.root)["nonce"], self.nonce)
        self.assertEqual(self.record["stop_sha256"], hashlib.sha256(
            self.stop.read_bytes()).hexdigest())
        self.assertEqual(stat.S_IMODE(files[0].stat().st_mode), 0o600)
        self.assertEqual(len(terminal.records(self.root)), 1)

    def test_terminal_completes_same_record_only_once(self):
        self.finish()
        self.finish()
        self.assertEqual(len([p for p in (self.root / "state" / "terminal").glob("*.json")
                              if p.name != "current.json"]), 1)
        self.assertEqual(terminal.read(self.root, self.nonce)["outcome"], "failure")
        with self.assertRaises(GuardExceeded):
            terminal.terminal(self.root, self.nonce, "success")

    def test_historical_journal_and_prior_audit_do_not_block(self):
        with (self.root / ".worker-lease.jsonl").open("w") as stream:
            for index in range(1500):
                ident = "old-%04d" % index
                stream.write(json.dumps({"schema": lease.SCHEMA, "lease": ident,
                                         "owner": OWNER, "state": "active",
                                         "at_utc": 1}) + "\n")
                stream.write(json.dumps({"schema": lease.SCHEMA, "lease": ident,
                                         "owner": OWNER,
                                         "state": "released" if index % 2
                                         else "reconciled", "at_utc": 2}) + "\n")
            stream.write(json.dumps({"schema": lease.SCHEMA,
                                     "event": "stop_retired",
                                     "owner": OWNER}) + "\n")
        self.finish()
        self.assertEqual(terminal._active(self.root), [])
        audit = terminal.consume(self.root, self.nonce)
        self.assertEqual(audit["event"], terminal.AUDIT_EVENT)
        self.assertFalse(self.stop.exists())
        self.assertEqual(len(self.audits()), 1)

    def test_copied_real_journal(self):
        source = os.environ.get("IVANKA_REAL_JOURNAL_COPY")
        if not source:
            self.skipTest("no copied journal provided")
        with tempfile.TemporaryDirectory(prefix="guard-journal-copy-") as tmp:
            root = Path(tmp)
            (root / ".worker-lease.jsonl").write_bytes(Path(source).read_bytes())
            raw = sum(1 for event in lease.events(root)
                      if event.get("state") == "active")
            current = terminal._active(root)
            self.assertGreater(raw, 1000)
            self.assertLess(len(current), raw)
            self.assertTrue(all(item.get("state") not in lease.CLOSED
                                for item in current))

    def test_active_lease_defers_and_preserves_stop(self):
        lease.acquire(self.root, "live", "pilot", cid=CID, owner=OWNER)
        self.finish()
        with self.assertRaises(GuardExceeded) as caught:
            terminal.consume(self.root, self.nonce)
        self.assertEqual(caught.exception.reason, "lease_active")
        self.assertTrue(self.stop.is_file())
        self.assertEqual(self.audits(), [])

    def test_busy_lock_defers(self):
        self.finish()
        lock = self.root / ".global-worker.lock"
        with lock.open("a+") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            with self.assertRaises(GuardExceeded) as caught:
                terminal.consume(self.root, self.nonce)
            fcntl.flock(held.fileno(), fcntl.LOCK_UN)
        self.assertEqual(caught.exception.reason, "reservation_lock_busy")
        self.assertTrue(self.stop.is_file())

    def test_foreign_owner_fails_closed(self):
        self.stop.write_text("someone-else\n")
        self.finish()
        with self.assertRaises(GuardExceeded) as caught:
            terminal.consume(self.root, self.nonce)
        self.assertEqual(caught.exception.reason, "stop_owner_unauthorized")
        self.assertTrue(self.stop.is_file())

    def test_grant_expiry_terminal_recovers(self):
        terminal.terminal(self.root, self.nonce, "failure",
                          reason="grant_expired")
        audit = terminal.consume(self.root, self.nonce)
        self.assertEqual(audit["reason"], "grant_expired")
        self.assertFalse(self.stop.exists())

    def test_restart_after_backup_before_audit(self):
        self.finish()
        backup = terminal._dir(self.root) / ("STOP." + self.nonce + ".bak")
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(self.stop.read_bytes())
        self.assertEqual(terminal.consume(self.root, self.nonce)["event"],
                         terminal.AUDIT_EVENT)
        self.assertFalse(self.stop.exists())
        self.assertEqual(len(self.audits()), 1)

    def test_restart_after_audit_before_unlink(self):
        self.finish()
        backup = terminal._dir(self.root) / ("STOP." + self.nonce + ".bak")
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(self.stop.read_bytes())
        lease.append(self.root, {"schema": lease.SCHEMA,
                                 "event": terminal.AUDIT_EVENT,
                                 "owner": OWNER, "nonce": self.nonce,
                                 "stop_sha256": self.record["stop_sha256"]})
        audit = terminal.consume(self.root, self.nonce)
        self.assertEqual(audit["status"], "resumed")
        self.assertFalse(self.stop.exists())
        self.assertEqual(len(self.audits()), 1)

    def test_old_outcome_cannot_retire_new_same_owner_reservation(self):
        self.finish()
        newer = terminal.arm(self.root, OWNER, slot="p1-retry1")
        terminal.terminal(self.root, newer["nonce"], "failure",
                          reason="helper_copy")
        with self.assertRaises(GuardExceeded) as caught:
            terminal.consume(self.root, self.nonce)
        self.assertEqual(caught.exception.reason, "record_superseded")
        self.assertTrue(self.stop.is_file())
        terminal.consume(self.root, newer["nonce"])
        self.assertFalse(self.stop.exists())

    def test_replay_after_retirement_is_noop(self):
        self.finish()
        terminal.consume(self.root, self.nonce)
        self.assertEqual(terminal.consume(self.root, self.nonce)["status"],
                         "absent")
        self.assertEqual(len(self.audits()), 1)


if __name__ == "__main__":
    unittest.main()
