"""Outer-watch producer, tracked s6 consumer, and campaign-boundary tests."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assembler_bench import px_supervisor, px_terminal_recovery
from fail_closed_guard import lease, terminal
from fail_closed_guard.errors import GuardExceeded

OWNER = "agent-integration-owner"
REPO = Path(__file__).resolve().parent.parent
S6_SCRIPT = REPO / "scripts" / "px_cohort_s6_service.sh"


class TerminalLifecycleIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="px-terminal-integ-")
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        (self.root / "STOP").write_text(OWNER + "\n")

    def cli(self, *args):
        env = dict(os.environ, PYTHONPATH=str(REPO / "benchmarks"))
        return json.loads(subprocess.check_output(
            [sys.executable, "-m", "fail_closed_guard.terminal", *args,
             "--root", str(self.root)], env=env, text=True))

    def test_outer_watcher_arm_and_preflight_failure_no_case_began(self):
        """True outer preflight failure (0454 shape) ends the reservation."""
        out = self.root / "results-0454"
        out.mkdir()  # pre-created evidence path; no case ever began
        nonce = self.cli("arm", "--owner", OWNER,
                         "--slot", "outer-preflight")["nonce"]
        self.cli("finish", "--nonce", nonce, "--outcome", "failure",
                 "--reason", "preflight_out_exists")
        self.assertEqual(len(terminal.records(self.root)), 1)
        audit = self.cli("consume")[0]
        self.assertEqual(audit["reason"], "preflight_out_exists")
        self.assertFalse((self.root / "STOP").exists())

    def test_first_lane_done_second_pending_does_not_remove_stop(self):
        """A completed LANE is not a completed outer campaign."""
        nonce = self.cli("arm", "--owner", OWNER,
                         "--slot", "outer-campaign")["nonce"]
        # Per-lane runner is unchanged: no terminal record at a lane boundary.
        runner_tests = importlib.import_module("test_p1_bounded_pilot_runner")
        case = runner_tests.RunCaseTests("test_success_case_receipt_and_guard_fields")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.assertEqual(case._run_case()["result"]["status"], "success")
        self.assertEqual([r for r in terminal.records(self.root)
                          if r["outcome"] is not None], [])
        self.assertEqual(self.cli("consume"), [])
        self.assertTrue((self.root / "STOP").is_file())
        # Second lane still pending; only the outer watcher writes the verdict.
        self.cli("finish", "--nonce", nonce, "--outcome", "failure",
                 "--reason", "second_lane_blocked")
        self.assertEqual(self.cli("consume")[0]["status"], "recovered")
        self.assertFalse((self.root / "STOP").exists())

    def test_fresh_same_owner_nonce_supersedes_stale_consumer(self):
        """Pointer re-read under lock prevents unlinking a newer STOP."""
        old = terminal.arm(self.root, OWNER, slot="old-lane")
        terminal.terminal(self.root, old["nonce"], "failure",
                          reason="first_lane_failed")
        fresh = terminal.arm(self.root, OWNER, slot="fresh-campaign")
        terminal.terminal(self.root, fresh["nonce"], "failure",
                          reason="outer_failed")
        self.assertEqual(terminal.current(self.root)["nonce"], fresh["nonce"])

        # Emulate a consumer that read the old pointer before the lock and a
        # fresh pointer at the locked recheck; it must fail closed.
        stale = {"nonce": old["nonce"], "owner": OWNER}
        real_current = terminal.current
        calls = []

        def switching(root):
            calls.append(1)
            return stale if len(calls) == 1 else real_current(root)

        with patch.object(terminal, "current", switching):
            with self.assertRaises(GuardExceeded) as caught:
                terminal.consume(self.root, old["nonce"])
            self.assertEqual(caught.exception.reason, "record_superseded")
        self.assertTrue((self.root / "STOP").is_file())
        # The current reservation is still recoverable.
        self.assertEqual(terminal.consume(self.root,
                                          fresh["nonce"])["status"], "recovered")
        self.assertFalse((self.root / "STOP").exists())

    def test_tracked_s6_script_carries_and_runs_the_consumer(self):
        source = S6_SCRIPT.read_text()
        self.assertIn("-m fail_closed_guard.terminal consume", source)
        self.assertIn('if [ -f "$STOP" ]', source)
        record = terminal.arm(self.root, OWNER, slot="tracked-s6")
        terminal.terminal(self.root, record["nonce"], "failure",
                          reason="grant_expired")
        cid = "e" * 64
        lease.acquire(self.root, "other-arm", "pilot", owner=OWNER, cid=cid)
        env = dict(os.environ, PYTHONPATH=str(REPO / "benchmarks"))
        cmd = [sys.executable, "-m", "fail_closed_guard.terminal",
               "consume", "--root", str(self.root)]
        self.assertEqual(json.loads(subprocess.check_output(
            cmd, env=env, text=True))[0]["reason"], "lease_active")
        self.assertTrue((self.root / "STOP").is_file())
        lease.release(self.root, "other-arm", owner=OWNER, cid=cid)
        self.assertEqual(json.loads(subprocess.check_output(
            cmd, env=env, text=True))[0]["status"], "recovered")
        self.assertFalse((self.root / "STOP").exists())

    def test_supervisor_reuses_same_consumer(self):
        with tempfile.TemporaryDirectory(prefix="px-sup-hook-") as tmp:
            root = Path(tmp)
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps({}))
            source = type("Source", (), {"case": lambda self, c, a: None})()
            supervisor = px_supervisor.BackgroundSupervisor(
                root / "registry.json", baseline, source, root,
                runner=lambda *a, **k: None)

            def fake_pending(plan_, pending):
                yield {"cohort": "synthetic", "tool_id": "minia",
                       "alias": "PX-A", "input_sha256": "c" * 64}

            with patch.object(px_supervisor.sched, "build_plan",
                              return_value={"tools": [], "pending": []}), \
                    patch.object(px_supervisor, "balanced_pending", fake_pending), \
                    patch.object(px_supervisor, "verify_handoff", return_value=True), \
                    patch.object(px_supervisor.BackgroundSupervisor, "_run_arm",
                                 return_value="success"), \
                    patch.object(px_terminal_recovery, "consume_records") as hook:
                supervisor.start(armed=True)
            self.assertEqual(hook.call_count, 2)


if __name__ == "__main__":
    unittest.main()
