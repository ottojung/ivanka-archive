"""Hermetic integration regression for the P1 one-shot service/launcher contract.

The 05:27:38Z P1 invocation failed closed before any arm because the s6 service
pre-created OUT with `mkdir -p "$STATE" "$OUT"`, while the frozen launcher
refuses any pre-existing evidence path. These tests exercise the ACTUAL frozen
launcher main() (with only preflight, boundary and lane execution stubbed) and
a faithful model of the service's consumed-once marker. No live service, STOP,
lease, worker, OUT, grant, podman store or running benchmark is touched; reads
of the pinned launcher are read-only.
"""
import hashlib
import importlib.util
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

LAUNCHER = Path("/workspace/p1-fijql-durable-20261129/integrated/launch_integrated.py")
WRAPPER = Path("/workspace/p1-fijql-durable-20261129/integrated/launch_integrated.sh")
LAUNCHER_SHA = "e7b22247e6666892f49e3b2f5492f1995fbd8962ca2e63d3810c672388ec5191"
WRAPPER_SHA = "428172d49efecaecef60343c7a5daf650484e0346874b9a4fe2fe39000e1599c"
OWNER = "agent-UNZbwJhfujc2BbDNDtWgYq-practices"
SLOT = "p1-b0b13c60-7817477e-UNZbw-20261130T0454Z"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_launcher():
    spec = importlib.util.spec_from_file_location(
        "p1_integrated_launcher_contract", LAUNCHER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(LAUNCHER.is_file(), "frozen launcher not present on this host")
class IntegratedServiceContractTest(unittest.TestCase):
    def setUp(self):
        self.L = load_launcher()
        tmp = tempfile.TemporaryDirectory(prefix="p1-service-contract-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.state = self.base / "state"
        self.state.mkdir()

    def argv(self, out, *, dry_run=False):
        args = [str(LAUNCHER), "--owner", OWNER, "--slot", SLOT,
                "--out", str(out), "--state", str(self.state)]
        if dry_run:
            args.append("--dry-run")
        return args

    def stubs(self, *, lane_rc=0):
        calls = {"preflight": 0, "boundary": [], "lanes": [], "retire": []}

        def preflight(log):
            calls["preflight"] += 1
            log("PREFLIGHT pins OK")

        def boundary(owner, log):
            calls["boundary"].append(owner)

        def run_lane(lane, owner, slot, out, state, logfile, log):
            calls["lanes"].append(lane["name"])
            return lane_rc

        def retire(owner, log):
            calls["retire"].append(owner)

        patches = (
            patch.object(self.L, "preflight", preflight),
            patch.object(self.L, "boundary_clear", boundary),
            patch.object(self.L, "run_lane", run_lane),
            patch.object(self.L, "retire_stop_guarded", retire),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        return calls

    def log_lines(self):
        return (self.state / "integrated.log").read_text().splitlines()

    def test_frozen_launcher_pin_and_source_order_contract(self):
        self.assertEqual(sha256(LAUNCHER), LAUNCHER_SHA)
        self.assertEqual(sha256(WRAPPER), WRAPPER_SHA)
        source = LAUNCHER.read_text()
        # The refuse-reuse check must precede any boundary work or try/finally;
        # a pre-created OUT is therefore a preflight fail-closed, not an arm.
        refuse = source.index("if out.exists():")
        self.assertLess(refuse, source.index("boundary_clear(args.owner, log)"))
        self.assertLess(refuse, source.index("    try:\n        for lane in LANES:"))
        self.assertLess(refuse, source.index("out.mkdir(parents=True)"))
        self.assertLess(source.index("state.mkdir(parents=True, exist_ok=True)"),
                        refuse)
        # Receipt/log provenance: state log is opened in append mode only.
        self.assertIn("logfile.open('a')", source)
        self.assertNotIn("logfile.open('w')", source)

    def test_real_preflight_pins_are_read_only_and_intact(self):
        events = []
        self.L.preflight(lambda msg: events.append(msg))
        self.assertEqual(events, ["PREFLIGHT pins OK"])

    def test_service_precreated_out_refuses_before_boundary_and_appends_log(self):
        # This is exactly what the 05:27 service did: mkdir -p "$STATE" "$OUT".
        out = self.base / "precreated-out"
        out.mkdir()
        (self.state / "integrated.log").write_text("SEED prior terminal line\n")
        calls = self.stubs()
        with patch.object(sys, "argv", self.argv(out)):
            with self.assertRaises(SystemExit) as caught:
                self.L.main()
        self.assertIn("evidence path exists, refuse reuse", str(caught.exception))
        self.assertEqual(calls["boundary"], [])
        self.assertEqual(calls["lanes"], [])
        self.assertEqual(calls["retire"], [])
        self.assertEqual(calls["preflight"], 1)
        lines = self.log_lines()
        self.assertEqual(lines[0], "SEED prior terminal line")
        self.assertTrue(any("PREFLIGHT pins OK" in line for line in lines))
        self.assertEqual(list(out.iterdir()), [])  # launcher mutated nothing

    def test_fresh_out_runs_both_lanes_and_log_appends_across_invocations(self):
        calls = self.stubs()
        first_out = self.base / "fresh-out-1"
        self.assertFalse(first_out.exists())
        with patch.object(sys, "argv", self.argv(first_out)):
            self.assertEqual(self.L.main(), 0)
        self.assertTrue(first_out.is_dir())
        self.assertEqual(calls["lanes"], ["period", "coherent"])
        self.assertEqual(calls["boundary"], [OWNER])
        self.assertEqual(calls["retire"], [OWNER])
        self.assertTrue(any("INTEGRATED rc=0" in line for line in self.log_lines()))

        second_out = self.base / "fresh-out-2"
        with patch.object(sys, "argv", self.argv(second_out)):
            self.assertEqual(self.L.main(), 0)
        lines = self.log_lines()
        self.assertEqual(sum("PREFLIGHT pins OK" in line for line in lines), 2)
        self.assertEqual(sum("INTEGRATED rc=0" in line for line in lines), 2)
        self.assertEqual(calls["lanes"],
                         ["period", "coherent", "period", "coherent"])

    def test_consumed_once_marker_blocks_second_invocation_after_failure(self):
        marker = self.state / "invoked.once"

        def claim_once():
            try:
                fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                return False
            os.write(fd, ("invoked %d\n" % int(time.time())).encode())
            os.fsync(fd)
            os.close(fd)
            return True

        self.assertTrue(claim_once())
        first_sha = sha256(marker)
        log = (self.state / "grant.log")
        calls = self.stubs()
        precreated = self.base / "precreated-out"
        precreated.mkdir()
        with patch.object(sys, "argv", self.argv(precreated)):
            with self.assertRaises(SystemExit):
                self.L.main()
        log.write_text("ONCE consumed; no re-invoke\n")
        self.assertFalse(claim_once(), "consumed ONCE must never be re-claimed")
        self.assertEqual(sha256(marker), first_sha)
        self.assertEqual(calls["boundary"], [])
        self.assertEqual(calls["lanes"], [])
        self.assertIn("ONCE consumed; no re-invoke", log.read_text())

    def test_dry_run_cannot_validate_out_contract(self):
        out = self.base / "precreated-out"
        out.mkdir()
        calls = self.stubs()
        with patch.object(sys, "argv", self.argv(out, dry_run=True)):
            self.assertEqual(self.L.main(), 0)
        self.assertEqual(calls["boundary"], [])
        self.assertEqual(calls["lanes"], [])
        self.assertTrue(any("HERMETIC_MOCK_OK" in line for line in self.log_lines()))
        # Dry run returns before the refuse-reuse check, so only a real main()
        # invocation with a fresh OUT can validate the integration contract.


if __name__ == "__main__":
    unittest.main()
