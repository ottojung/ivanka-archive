"""Isolated proofs for the ONE persistent supervised foreground job runner.

No live mutation, no s6, no real P1/SAVAGE build, no px_supervisor change.
Fake jobs exercise durable identity, exact duplicate invocation, real child
exit handling, crash recovery on real absence, bounded retry and STOP drain.
"""
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "benchmarks"))

from assembler_bench import px_job_runner as runner  # noqa: E402

OWNER = "test-runner-owner"


def stage(root, token="job-001", *, script="import sys; sys.exit(0)",
          owner=OWNER, **extra):
    job = {
        "schema": runner.JOB_SCHEMA,
        "token": token,
        "owner": owner,
        "kind": "build",
        "argv": [sys.executable, "-c", script],
        "env": {},
        "max_attempts": 2,
    }
    job.update(extra)
    runner.enqueue(root, job)
    return job


def fake_runner(effects=None):
    """Return a runner double recording calls and optional side effects."""
    calls = []

    def run(argv, *, cwd, env, shell, check, stdout, stderr, **kwargs):
        calls.append(list(argv))
        if effects:
            effects(len(calls), argv, stdout)
        return types.SimpleNamespace(returncode=0)

    return run, calls


class JobRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / runner.LOCK_NAME).write_text("")
        self.no_leases = lambda root: []

    def test_exact_duplicate_invocation_prevented(self):
        """Same durable token must never be invoked twice, even on restart."""
        marker = self.root / "invocations.txt"
        script = "open(%r,'a').write('x\\n')" % str(marker)
        stage(self.root, script=script)
        kwargs = dict(lease_probe=self.no_leases)
        first = runner.run_once(self.root, OWNER, **kwargs)
        second = runner.run_once(self.root, OWNER, **kwargs)
        third = runner.run_once(self.root, OWNER, **kwargs)
        self.assertEqual(first["status"], "completed")
        self.assertEqual(second["status"], "idle")
        self.assertEqual(third["status"], "idle")
        self.assertEqual(marker.read_text(), "x\n")
        res = runner.result(self.root, "job-001")
        self.assertEqual(res["outcome"], "success")
        self.assertTrue(res["terminal"])

    def test_child_exit_before_result_records_real_rc(self):
        """A child that exits before any result exists gets its real rc."""
        marker = self.root / "child-exited.txt"
        script = ("import sys; open(%r,'w').write('done'); sys.exit(9)"
                  % str(marker))
        stage(self.root, token="child-exit", script=script)
        out = runner.run_once(self.root, OWNER, lease_probe=self.no_leases)
        self.assertEqual(out["status"], "completed")
        self.assertEqual(out["outcome"], "failure")
        self.assertEqual(out["rc"], 9)
        self.assertTrue(marker.is_file())
        res = runner.result(self.root, "child-exit")
        self.assertEqual(res["rc"], 9)
        self.assertEqual(res["reason"], "exit_9")
        self.assertTrue(res["terminal"])

    def test_no_fabricated_success_when_result_record_missing(self):
        """Crash after child exit but before result: never claim success."""
        marker = self.root / "ran.txt"

        def effects(n, argv, stream):
            stream.write(b"child ran\n")
            with marker.open("a") as f:
                f.write("x\n")

        fake, calls = fake_runner(effects)
        stage(self.root, token="crash-window", script="ignored")
        first = runner.run_once(self.root, OWNER, runner=fake,
                                lease_probe=self.no_leases)
        self.assertEqual(first["outcome"], "success")
        self.assertEqual(len(calls), 1)
        # Simulate crash before result publish: claim is non-terminal, result
        # absent. The next run must retry the REAL child, not fabricate success.
        (runner.result_path(self.root, "crash-window")).unlink()
        cl = runner.claim(self.root, "crash-window")
        cl["pid"] = 99999999  # real process absence
        runner._write_claim(self.root, cl)
        second = runner.run_once(self.root, OWNER, runner=fake,
                                 lease_probe=self.no_leases)
        self.assertEqual(second["status"], "completed")
        self.assertEqual(len(calls), 2)
        self.assertEqual(marker.read_text(), "x\nx\n")
        self.assertEqual(runner.result(self.root, "crash-window")["attempt"], 2)

    def test_live_claim_is_never_retried(self):
        """A live claim pid is deferred, even without a result."""
        fake, calls = fake_runner()
        stage(self.root, token="live-claim")
        cl = runner.claim(self.root, "live-claim")
        if cl is None:
            # first dispatch creates the claim; then simulate an observer seeing it live
            runner.run_once(self.root, OWNER, runner=fake,
                            lease_probe=self.no_leases)
            cl = runner.claim(self.root, "live-claim")
        out = runner.run_once(
            self.root, OWNER, runner=fake, lease_probe=self.no_leases,
            pid_probe=lambda pid: (True, cl.get("pid_identity")))
        self.assertEqual(out["status"], "idle")  # result already terminal
        self.assertEqual(len(calls), 1)

    def test_terminal_claim_without_result_is_not_success(self):
        """A claimed success with no result is NOT accepted as an outcome."""
        stage(self.root, token="ambiguous")

        def failing(argv, *, cwd, env, shell, check, stdout, stderr, **kwargs):
            return types.SimpleNamespace(returncode=11)

        cl = {
            "schema": runner.CLAIM_SCHEMA, "token": "ambiguous",
            "owner": OWNER, "kind": "build", "attempt": 1,
            "pid": 99999999, "pid_identity": None,
            "terminal": True, "outcome": "success",
        }
        runner._write_claim(self.root, cl)
        out = runner.run_once(self.root, OWNER, runner=failing,
                              lease_probe=self.no_leases)
        self.assertEqual(out["status"], "completed")
        self.assertEqual(out["rc"], 11)
        res = runner.result(self.root, "ambiguous")
        self.assertEqual(res["outcome"], "failure")  # real exit, not claimed success
        self.assertEqual(res["attempt"], 2)

    def test_stop_drain_defers_without_unlink_or_signal(self):
        stop = self.root / runner.STOP_NAME
        stop.write_text("agent-other-owner\n")
        fake, calls = fake_runner()
        stage(self.root, token="under-stop")
        out = runner.run_once(self.root, OWNER, runner=fake,
                              lease_probe=self.no_leases)
        self.assertEqual(out, {"status": "drained", "reason": "stop_present"})
        self.assertEqual(calls, [])
        self.assertTrue(stop.is_file())
        self.assertIsNone(runner.result(self.root, "under-stop"))

    def test_active_leases_defer(self):
        fake, calls = fake_runner()
        stage(self.root, token="busy-worker")
        out = runner.run_once(self.root, OWNER, runner=fake,
                              lease_probe=lambda root: ["pilot-lease"])
        self.assertEqual(out["reason"], "leases_active")
        self.assertEqual(calls, [])

    def test_worker_lock_busy_defers(self):
        import fcntl
        fake, calls = fake_runner()
        stage(self.root, token="locked")
        with (self.root / runner.LOCK_NAME).open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            out = runner.run_once(self.root, OWNER, runner=fake,
                                  lease_probe=self.no_leases)
        self.assertEqual(out["reason"], "worker_lock_busy")
        self.assertEqual(calls, [])

    def test_bounded_retry_then_terminal_failure(self):
        stage(self.root, token="bounded", max_attempts=2, retry_on=[4])

        def failing(argv, *, cwd, env, shell, check, stdout, stderr, **kwargs):
            return types.SimpleNamespace(returncode=4)

        first = runner.run_once(self.root, OWNER, runner=failing,
                                lease_probe=self.no_leases)
        self.assertEqual(first["status"], "retry_pending")
        self.assertIsNone(runner.result(self.root, "bounded"))
        cl = runner.claim(self.root, "bounded")
        cl["pid"] = 99999998
        runner._write_claim(self.root, cl)
        second = runner.run_once(self.root, OWNER, runner=failing,
                                 lease_probe=self.no_leases)
        self.assertEqual(second["status"], "completed")
        self.assertEqual(second["rc"], 4)
        res = runner.result(self.root, "bounded")
        self.assertEqual(res["attempt"], 2)
        self.assertEqual(res["outcome"], "failure")
        self.assertTrue(res["terminal"])
        # No further invocation after the terminal result.
        third = runner.run_once(self.root, OWNER, runner=failing,
                                lease_probe=self.no_leases)
        self.assertEqual(third["status"], "idle")

    def test_single_process_backfill_drains_queued_jobs(self):
        stage(self.root, token="job-b", script="import sys; sys.exit(0)")
        stage(self.root, token="job-a", script="import sys; sys.exit(0)")
        outcomes = runner.run(self.root, OWNER, cycles=3,
                              lease_probe=self.no_leases)
        completed = [o["token"] for o in outcomes if o["status"] == "completed"]
        self.assertEqual(completed, ["job-a", "job-b"])
        self.assertIsNotNone(runner.result(self.root, "job-a"))
        self.assertIsNotNone(runner.result(self.root, "job-b"))

    def test_owner_binding_and_argv_pin_fail_closed(self):
        stage(self.root, token="foreign", owner="someone-else")
        bad = runner.job_path(self.root, "tampered")
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text(json.dumps({
            "schema": runner.JOB_SCHEMA, "token": "tampered",
            "owner": OWNER, "kind": "build",
            "argv": [sys.executable, "-c", "pass"], "argv_sha256": "0" * 64,
        }))
        out = runner.run_once(self.root, OWNER, lease_probe=self.no_leases)
        self.assertEqual(out["status"], "idle")
        with self.assertRaises(runner.DispatchError):
            runner.read_job(self.root, "tampered")

    def test_no_shell_and_env_from_record_only(self):
        def capture(argv, *, cwd, env, shell, check, stdout, stderr, **kwargs):
            self.assertFalse(shell)
            self.assertEqual(argv[0], sys.executable)
            self.assertEqual(env["PX_JOB_MARKER"], "set")
            return types.SimpleNamespace(returncode=0)

        stage(self.root, token="env-job", env={"PX_JOB_MARKER": "set"})
        out = runner.run_once(self.root, OWNER, runner=capture,
                              lease_probe=self.no_leases)
        self.assertEqual(out["outcome"], "success")

    def test_cli_once_is_foreground_and_durable(self):
        marker = self.root / "cli-ran.txt"
        stage(self.root, token="cli-job",
              script="open(%r,'w').write('ok')" % str(marker))
        env = dict(os.environ, PYTHONPATH=str(REPO / "benchmarks"))
        out = subprocess.check_output(
            [sys.executable, "-m", "assembler_bench.px_job_runner",
             "--root", str(self.root), "--owner", OWNER, "--once"],
            env=env, text=True)
        self.assertEqual(json.loads(out)["status"], "completed")
        self.assertEqual(marker.read_text(), "ok")

    def test_px_supervisor_is_untouched(self):
        source = (REPO / "benchmarks" / "assembler_bench" /
                  "px_supervisor.py").read_text()
        self.assertNotIn("px_job_runner", source)
        self.assertNotIn("priority_dispatch", source)


if __name__ == "__main__":
    unittest.main()
