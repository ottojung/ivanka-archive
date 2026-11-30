"""Stub-only pre-spawn proof for the corrected R002 frozen-panel grant.

The single guarded admission exercised here never launches MiCall: the
``execute`` collaborator of ``remap_pilot_cli.execute_report`` is replaced by
a recording stub. The real grant validation, panel digest equality and
pre-spawn fail-closed checks run unchanged. Exact coordinator artifacts are
read byte-for-byte; their SHAs are asserted before any proof is emitted.

No container, lease, receipt, score, STOP, lock or live publication is
produced. This module is also runnable as an offline proof emitter::

    PYTHONPATH=benchmarks python3 -m benchmarks.test_remap_pre_spawn_proof
"""
import contextlib
import hashlib
import io
import json
import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from assembler_bench import px_remap_dispatch as dispatch
from assembler_bench import remap_pilot_cli as cli
from assembler_bench import remap_runner as runner
from fail_closed_guard import heartbeat

STAMP = "20261127T120000Z"
TOKEN = "deadbeef"
R1_NAME = "R001_L001_R1_001.fastq.gz"
R2_NAME = "R001_L001_R2_001.fastq.gz"
R1_BYTES = b"hermetic-read-one\n"
R2_BYTES = b"hermetic-read-two\n"
NOW = 1_700_000_000.0

# Exact coordinator-provided artifacts (all read-only here).
CORRECTED_GRANT = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r002-grant-template-20261129.json")
SCORING_PANEL = Path(
    "/workspace/twfJQwQ-v9ro-coordinator-artifacts/posthoc-panel-018f6ab2.json")
SCHEDULING_PANEL = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r002-662-case-panel-20261129.json")
PUBLICATION_REGISTRY = Path(
    "/workspace/YCFluvWKhAem0xYTtXHk3v-r001-publication-registry-20261130.json")
CORRECTED_GRANT_SHA = (
    "d9c3b1c1368320d48eaf6a0b1c822e9f9bb6a725ddd2c36f695c8fb99ef6c95e")
SCORING_PANEL_SHA = (
    "018f6ab2e28a6abbbc2ba9dbaa522a42c8c45531276530a8956489f8e21cc4a8")
SCHEDULING_PANEL_SHA = (
    "d976ce0ab3603a0733a58e4a435f3beb8dade25f19e3ea640dfab5525ea8562e")
PUBLICATION_REGISTRY_SHA = (
    "483d94db50588583bd206e16ba509e9ed80d8e2bf858cd0206f1f22a9ca353da")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class _Probe(cli.LiveProbes):
    """Deterministic host observations; the real preflight logic still runs."""

    def __init__(self):
        self.stop_state = {"armed": True, "owner": "operator-test"}

    def disk_free(self, path, *, reserve_bytes=None):
        raise AssertionError("Intent018: no disk query in a remap path")

    def lock_free(self, path):
        return True

    def image(self, image_id, image_digest, storage_conf):
        return {"present": True, "digest": image_digest}

    def stop(self, path):
        return dict(self.stop_state)

    def watchdog(self, path, graphroot, snapshot=None):
        return super().watchdog(path, graphroot, snapshot=snapshot)

    def environment(self, storage_conf):
        return {"clean": True, "ambient": [],
                "foreign_storage_conf": False}

    def cid_absent(self, cidfile):
        return True

    def git_head(self):
        return "hermetic-head"


class PreSpawnProof:
    """Build one hermetic, authority-shaped pre-spawn fixture."""

    def __init__(self, panel_path, *, panel_sha=None):
        self.tmp = tempfile.TemporaryDirectory(prefix="remap-prespawn-")
        self.root = Path(self.tmp.name)
        self.reads = self.root / "reads"
        self.reads.mkdir()
        (self.reads / R1_NAME).write_bytes(R1_BYTES)
        (self.reads / R2_NAME).write_bytes(R2_BYTES)
        self.r1, self.r2 = _sha(R1_BYTES), _sha(R2_BYTES)
        document = {
            "schema": "ivanka.remap.read-pair-preflight.v1",
            "counts": {"physical": 198, "synthetic": 464},
            "errors": [], "truth_opened": False,
            "physical_manifest_sha256": "e" * 64,
            "synthetic_cohort_sha256": "f" * 64,
            "cases": [
                {"alias": f"PX-R{i:03d}", "cohort": "physical",
                 "reads": {"R1": {"sha256": self.r1 if i == 1 else "a" * 64,
                                  "source_verified": True, "bytes": len(R1_BYTES)},
                           "R2": {"sha256": self.r2 if i == 1 else "b" * 64,
                                  "source_verified": True, "bytes": len(R2_BYTES)}}}
                for i in range(1, 199)] + [
                {"alias": f"PX-H{i:03d}", "cohort": "synthetic",
                 "reads": {"R1": {"sha256": "c" * 64,
                                  "source_verified": True, "bytes": 1},
                           "R2": {"sha256": "d" * 64,
                                  "source_verified": True, "bytes": 1}}}
                for i in range(1, 465)]}
        raw = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
        self.manifest_path = self.root / "readback.json"
        self.manifest_path.write_bytes(raw)
        self.storage_conf = self.root / "storage.conf"
        self.graphroot = str(self.root / "store")
        self.storage_conf.write_text(
            '[storage]\ndriver = "overlay"\n'
            f'graphroot = "{self.graphroot}"\nrunroot = "{self.root / "run"}"\n')
        self.guard = self.root / "guard"
        self.guard.mkdir()
        self.lock = self.guard / ".global-worker.lock"
        self.lock.write_text("")
        self.stop_path = self.guard / ".remap-pilot.STOP"
        self.stop_path.write_text("operator-test\n")
        self.watchdog_path = self.guard / ".watchdog-alive.json"
        identity = heartbeat.identity(os.getpid())
        self.snapshot = {os.getpid(): {
            "starttime": identity["fingerprint"][0],
            "pid_ns": identity["fingerprint"][1]}}
        self.watchdog_path.write_text(json.dumps({
            "schema": "ivanka.watchdog-alive.v1", "at_utc": time.time(),
            "graphroot": self.graphroot, "pid": os.getpid(),
            "fingerprint": identity["fingerprint"],
            "cmdline_sha": identity["cmdline_sha"]}, sort_keys=True))
        self.attempt = self.root / "attempt"
        self.attempt.mkdir()
        self.cidfile = self.attempt / "cid"
        self.config = replace(
            cli.ReadinessConfig(), manifest_path=self.manifest_path,
            manifest_sha256=_sha(raw), guard_root=self.guard,
            lock_path=self.lock, stop_path=self.stop_path,
            watchdog_path=self.watchdog_path, storage_conf=self.storage_conf)
        self.probes = _Probe()
        self.panel_path = Path(panel_path)
        self._panel_patch = None
        if panel_sha is not None and panel_sha != runner.PANEL_SHA256:
            self._panel_patch = patch.object(runner, "PANEL_SHA256", panel_sha)
            self._panel_patch.start()
        self.authorization = self.root / "authorization.json"
        self.authorization.write_text(json.dumps({
            "schema": cli.AUTHORIZATION_SCHEMA, "id": "auth-prespawn-proof",
            "issue": cli.ISSUE_ID, "operator": "operator-test", "alias": "R001",
            "run_id": f"remap-real-{STAMP.lower()}-{TOKEN}",
            "token_sha256": _sha(TOKEN.encode()), "scope": cli.AUTHORIZATION_SCOPE,
            "expires_at_utc": time.time() + 3600,
            "watchdog_graphroot": self.graphroot},
            sort_keys=True))
        self.checker = self.root / "watchdog-checker.json"
        self.checker.write_text(json.dumps({
            "schema": cli.WATCHDOG_CHECKER_SCHEMA, "ready": True,
            "identity_bound": True, "pid_ns": identity["fingerprint"][1],
            "starttime": identity["fingerprint"][0], "at_utc": time.time()},
            sort_keys=True))

    def close(self):
        if self._panel_patch is not None:
            self._panel_patch.stop()
        self.tmp.cleanup()

    def run(self, panel_path):
        """One guarded pre-spawn attempt with a recording execute stub."""
        calls = []

        def stub(pilot, **kwargs):
            calls.append((pilot, kwargs))
            return {"schema": runner.RECEIPT_SCHEMA,
                    "run_id": kwargs["plan"]["run_id"], "alias": pilot.alias,
                    "status": "measured", "receipt_sha256": "a" * 64,
                    "qualification_claim": "NONE"}

        report = cli.execute_report(
            alias="R001", reads_dir=self.reads, attempt_dir=self.attempt,
            cidfile=self.cidfile, stamp=STAMP, token=TOKEN,
            operator="operator-test", authorization_file=self.authorization,
            watchdog_checker_file=self.checker, panel_path=Path(panel_path),
            config=self.config, probes=self.probes,
            snapshot=lambda: self.snapshot, execute=stub,
            global_stop_path=None)
        return report, calls


def _grant_record(panel_path, panel_sha, *, expires=NOW + 3600):
    return {
        "schema": dispatch.GRANT_SCHEMA,
        "operator": "<COORDINATOR_SET_EXACT_REMAP_STOP_OWNER>",
        "aliases": [], "cohorts": ["physical", "synthetic"],
        "panel_path": str(panel_path), "panel_sha256": panel_sha,
        "acceptance_effect": "none", "expires_at_utc": expires}


def _service(tmp, record):
    path = Path(tmp) / "remap-grant.json"
    path.write_text(json.dumps(record, sort_keys=True))
    return dispatch.RemapDispatch(
        tmp, grant_path=path, config=cli.ReadinessConfig(), clock=lambda: NOW)


class HermeticPreSpawnTests(unittest.TestCase):
    """Pre-spawn digest equality and fail-closed behavior without host data."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="prespawn-hermetic-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.panel = root / "panel.json"
        self.panel.write_bytes(b'{"hermetic":"frozen-scoring-panel"}')
        self.panel_sha = _sha(self.panel.read_bytes())
        self.fixture = PreSpawnProof(self.panel, panel_sha=self.panel_sha)
        self.addCleanup(self.fixture.close)
        self.other_panel = root / "scheduling-manifest.json"
        self.other_panel.write_bytes(b'{"hermetic":"662-arm-scheduling-manifest"}')

    def test_exact_frozen_panel_reaches_the_stub_once(self):
        report, calls = self.fixture.run(self.panel)
        self.assertTrue(report["executed"])
        self.assertEqual(len(calls), 1)
        pilot, kwargs = calls[0]
        self.assertEqual(pilot.panel_path, str(self.panel))
        self.assertEqual(pilot.panel_sha256, self.panel_sha)
        self.assertEqual(pilot.alias, "R001")
        self.assertFalse(pilot.truth_fasta)
        self.assertEqual(kwargs["plan"]["qualification_claim"], "NONE")
        self.assertFalse(kwargs["plan"]["reference"]["truth_mounted"])
        self.assertEqual(kwargs["operator_owner"], "operator-test")
        self.assertEqual(kwargs["stop_path"], self.fixture.config.stop_path)
        self.assertIsNone(kwargs["global_stop_path"])
        self.assertFalse((self.fixture.attempt / "receipt.json").exists())

    def test_wrong_panel_fails_closed_before_the_stub(self):
        report, calls = self.fixture.run(self.other_panel)
        self.assertFalse(report["executed"])
        self.assertIn("panel_digest_drift", report["blockers"])
        self.assertEqual(calls, [])
        self.assertFalse((self.fixture.attempt / "receipt.json").exists())

    def test_zero_expiry_grant_fails_closed(self):
        service = _service(self.tmp.name, _grant_record(
            self.panel, self.panel_sha, expires=0))
        with self.assertRaisesRegex(ValueError, "remap grant expired"):
            service._grant("R001")

    def test_grant_pins_only_the_frozen_panel(self):
        service = _service(self.tmp.name, _grant_record(
            self.panel, self.panel_sha))
        operator, panel, expires = service._grant("R001")
        self.assertEqual(panel, self.panel)
        self.assertEqual(expires, NOW + 3600)
        self.assertTrue(operator)
        service = _service(self.tmp.name, _grant_record(
            self.other_panel, _sha(self.other_panel.read_bytes())))
        with self.assertRaisesRegex(ValueError, "frozen scoring panel"):
            service._grant("R001")


@unittest.skipUnless(
    CORRECTED_GRANT.is_file() and SCORING_PANEL.is_file()
    and SCHEDULING_PANEL.is_file() and PUBLICATION_REGISTRY.is_file(),
    "exact coordinator pre-spawn artifacts not present")
class ExactArtifactPreSpawnTests(unittest.TestCase):
    """Exact SHAs plus one stub-only pre-spawn proof; no launch anywhere."""

    def test_exact_artifacts_and_stub_only_pre_spawn(self):
        self.assertEqual(_sha(CORRECTED_GRANT.read_bytes()), CORRECTED_GRANT_SHA)
        self.assertEqual(_sha(SCORING_PANEL.read_bytes()), SCORING_PANEL_SHA)
        self.assertEqual(_sha(SCHEDULING_PANEL.read_bytes()),
                         SCHEDULING_PANEL_SHA)
        self.assertEqual(_sha(PUBLICATION_REGISTRY.read_bytes()),
                         PUBLICATION_REGISTRY_SHA)
        self.assertEqual(SCORING_PANEL_SHA, runner.PANEL_SHA256)

        fixture = PreSpawnProof(SCORING_PANEL)
        self.addCleanup(fixture.close)
        report, calls = fixture.run(SCORING_PANEL)
        self.assertTrue(report["executed"])
        self.assertEqual(len(calls), 1)
        pilot, kwargs = calls[0]
        self.assertEqual(pilot.panel_sha256, SCORING_PANEL_SHA)
        self.assertEqual(kwargs["plan"]["qualification_claim"], "NONE")
        self.assertFalse(kwargs["plan"]["reference"]["truth_mounted"])
        self.assertFalse((fixture.attempt / "receipt.json").exists())

        drift, skipped = fixture.run(SCHEDULING_PANEL)
        self.assertFalse(drift["executed"])
        self.assertEqual(drift["blockers"], ["panel_digest_drift"])
        self.assertEqual(skipped, [])

        with tempfile.TemporaryDirectory(prefix="prespawn-grant-") as td:
            closed = _service(td, _grant_record(
                SCORING_PANEL, SCORING_PANEL_SHA, expires=0))
            with self.assertRaisesRegex(ValueError, "remap grant expired"):
                closed._grant("R001")
            admitted = _service(td, _grant_record(
                SCORING_PANEL, SCORING_PANEL_SHA))
            operator, panel, expires = admitted._grant("R001")
            self.assertEqual(panel, SCORING_PANEL)
            bad = _service(td, _grant_record(
                SCHEDULING_PANEL, SCHEDULING_PANEL_SHA))
            with self.assertRaisesRegex(ValueError, "frozen scoring panel"):
                bad._grant("R001")


def offline_proof():
    """Emit the exact-SHA, stub-only proof record (no launch, no mutation)."""
    proof = {
        "schema": "ivanka.remap.pre-spawn-proof.v1",
        "real_execution": False,
        "launches": 0,
        "corrected_grant_sha256": CORRECTED_GRANT_SHA,
        "scoring_panel_sha256": SCORING_PANEL_SHA,
        "scheduling_panel_sha256": SCHEDULING_PANEL_SHA,
        "publication_registry_sha256": PUBLICATION_REGISTRY_SHA,
        "grant_expires_at_utc": 0,
        "acceptance_effect": "none",
    }
    if not all(path.is_file() for path in (
            CORRECTED_GRANT, SCORING_PANEL, SCHEDULING_PANEL,
            PUBLICATION_REGISTRY)):
        proof["status"] = "artifacts_unavailable"
        return proof
    proof["artifact_shas_match"] = all(
        _sha(path.read_bytes()) == expected for path, expected in (
            (CORRECTED_GRANT, CORRECTED_GRANT_SHA),
            (SCORING_PANEL, SCORING_PANEL_SHA),
            (SCHEDULING_PANEL, SCHEDULING_PANEL_SHA),
            (PUBLICATION_REGISTRY, PUBLICATION_REGISTRY_SHA)))
    fixture = PreSpawnProof(SCORING_PANEL)
    try:
        report, calls = fixture.run(SCORING_PANEL)
        proof["admitted_panel_stub_calls"] = len(calls)
        proof["admitted_panel_executed_stub_only"] = report["executed"]
        pilot, kwargs = calls[0] if calls else ({}, {})
        proof["stub_panel_sha256"] = getattr(pilot, "panel_sha256", None)
        proof["qualification_claim"] = kwargs.get("plan", {}).get(
            "qualification_claim")
        proof["truth_mounted"] = kwargs.get("plan", {}).get(
            "reference", {}).get("truth_mounted")
        drift, skipped = fixture.run(SCHEDULING_PANEL)
        proof["scheduling_panel_blockers"] = drift["blockers"]
        proof["scheduling_panel_stub_calls"] = len(skipped)
        proof["receipt_written"] = (
            fixture.attempt / "receipt.json").exists()
    finally:
        fixture.close()
    with tempfile.TemporaryDirectory(prefix="prespawn-grant-") as td:
        closed = _service(td, _grant_record(
            SCORING_PANEL, SCORING_PANEL_SHA, expires=0))
        try:
            closed._grant("R001")
            proof["zero_expiry_fail_closed"] = False
        except ValueError as exc:
            proof["zero_expiry_fail_closed"] = (
                "remap grant expired" in str(exc))
    return proof


def main():
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        unittest.main(argv=["proof"], exit=False, verbosity=0)
    proof = offline_proof()
    print("REMAP_PRE_SPAWN_PROOF " + json.dumps(proof, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
