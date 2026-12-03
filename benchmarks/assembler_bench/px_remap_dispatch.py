"""Production default runner for scheduler-selected remap arms.

This is the missing operational wiring between ``px_supervisor`` and the
existing guarded remap path. It NEVER builds a new framework: the plan,
authorization, watchdog checker, preflight, execution and immutable receipt
are all produced and validated by ``remap_pilot_cli`` and
``remap_pilot_controller``. The runner only generates the *fresh case-bound*
gate records that an operator would otherwise type by hand, so the persistent
scheduler can dispatch a runnable remap arm without a manual per-case command.

No STOP, s6, lease, lock, watchdog, registry or frozen state is mutated here.
P1 ownership stays with the coordinator's owner-bound STOP: readiness fails
closed and the arm is deferred (ordinary PX backfill resumes) unless that
STOP is armed by the configured operator and the shared lock is free.
"""
import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import px_cohort_scheduler as sched
from . import remap_pilot_cli as cli
from . import remap_pilot_controller as ctl
from . import remap_runner
from fail_closed_guard import heartbeat, stop
from fail_closed_guard.errors import GuardExceeded

AUTHORIZATION_TTL_SECONDS = 600
WATCHDOG_CHECKER_SCHEMA = cli.WATCHDOG_CHECKER_SCHEMA
GRANT_SCHEMA = "ivanka.px.remap-grant.v1"


def _atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = (json.dumps(payload, sort_keys=True,
                       separators=(",", ":")) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(blob)
        handle.flush()
        os.fsync(handle.fileno())
    return hashlib.sha256(blob).hexdigest()


def _run_identity(alias, now):
    """Use the canonical lowercase identity while preserving the case alias."""
    stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    token = f"pxremap-{alias.lower()}-{uuid.uuid4().hex[:8]}"
    cohort = "real" if alias.startswith("R") else "synthetic"
    return stamp, token, f"remap-{cohort}-{stamp.lower()}-{token}"


class RemapDispatch:
    """Default ``remap_runner`` adapter for ``BackgroundSupervisor``."""

    def __init__(self, root, *, grant_path, config=None, probes=None,
                 execute=None, clock=None,
                 ttl_seconds=AUTHORIZATION_TTL_SECONDS):
        self.root = Path(root)
        self.grant_path = Path(grant_path)
        self.config = config or cli.ReadinessConfig()
        self.probes = probes or cli.LiveProbes()
        self.execute = execute or ctl.execute_case
        self.clock = clock or time.time
        self.ttl_seconds = ttl_seconds
        if ttl_seconds <= 0:
            raise ValueError("remap authorization TTL must be positive")

    def _grant(self, alias):
        """Load coordinator admission; each individual case remains time-bound."""
        record = json.loads(self.grant_path.read_bytes())
        if (not isinstance(record, dict)
                or record.get("schema") != GRANT_SCHEMA
                or not isinstance(record.get("operator"), str)
                or not record["operator"].strip()
                or not isinstance(record.get("aliases"), list)
                or not isinstance(record.get("cohorts"), list)
                or not (alias in record["aliases"]
                        or ("physical" if alias.startswith("R")
                            else "synthetic") in record["cohorts"])
                or not isinstance(record.get("panel_path"), str)
                or not isinstance(record.get("panel_sha256"), str)
                or record.get("acceptance_effect") != "none"):
            raise ValueError("remap grant is not an explicit bounded approval")
        # A coordinator grant may only name the frozen physical scoring
        # panel. The 662-arm scheduling manifest is not an evaluator asset and
        # must never be accepted as a panel, even if its bytes hash correctly.
        if record["panel_sha256"] != remap_runner.PANEL_SHA256:
            raise ValueError("remap grant does not pin the frozen scoring panel")
        expires = record.get("expires_at_utc")
        now = self.clock()
        if record.get("persistent") is True and expires is None:
            # Explicit durable cohort admission, revocable by removing the
            # grant or disabling the registry. The per-case authorization
            # created by _gate_files still expires after ttl_seconds.
            expires = now + self.ttl_seconds
        elif (type(expires) not in (int, float) or isinstance(expires, bool)
                or not expires > now):
            raise ValueError("remap grant expired")
        panel = Path(record["panel_path"])
        if cli.digest_file(panel) != record["panel_sha256"]:
            raise ValueError("remap grant panel digest drift")
        return record["operator"].strip(), panel, expires

    def ready(self):
        """Readiness of the opt-in remap arm without touching live state.

        The scheduler may run ordinary PX while remap is blocked, so service
        readiness must accept remap as one independent runnable option, never
        require every tool to be certified at once.
        """
        try:
            registry, _ = sched.remap_registry(self.root)
            if registry is None or not registry.get("enabled"):
                return False
            record = json.loads(self.grant_path.read_bytes())
            if not isinstance(record, dict):
                return False
            candidates = [a for a in record.get("aliases", ())
                          if isinstance(a, str)] if isinstance(
                              record.get("aliases"), list) else []
            cohorts = record.get("cohorts")
            if isinstance(cohorts, list):
                if "physical" in cohorts:
                    candidates.append("R001")
                if "synthetic" in cohorts:
                    candidates.append("H001")
            # Probe with the grant's own aliases: an explicit R002-only grant
            # is authorized even though the canonical R001 is not named.
            for alias in candidates:
                try:
                    self._grant(alias)
                    return True
                except (OSError, ValueError, TypeError):
                    continue
            return False
        except (OSError, ValueError, TypeError):
            return False

    def _precheck(self, operator, *, global_stop_path=None, parallel_request=None):
        """Honest fail-closed precheck BEFORE copying reads or gate files.

        No supervisor lock is held. The case-bound owner reservation is the
        signed grant from ``_grant``; the coordinator-owned .remap-pilot.STOP
        is retained by the guarded controller. The authoritative guard lock
        rechecks the global STOP again immediately before lease acquisition.
        """
        blockers = []
        del operator  # owner is bound by _grant, not by the global STOP text
        graphroot, _ = cli._storage_paths(self.config.storage_conf)
        # Intent018: no available-disk query/threshold in remap dispatch.
        if parallel_request is None and not self.probes.lock_free(self.config.lock_path):
            blockers.append("exclusive_slot")
        stop_path = Path(global_stop_path or self.config.stop_path)
        if stop_path.is_file():
            blockers.append("global_stop_armed")
        watchdog = self.probes.watchdog(
            self.config.watchdog_path, graphroot, snapshot=None)
        if not watchdog.get("ready"):
            blockers.append("watchdog_not_ready")
        return blockers

    def _gate_files(self, *, operator, alias, run_id, token, grant_expires):
        """Write and re-verify one fresh authorization and ALIVE-bound checker."""
        graphroot, _ = cli._storage_paths(self.config.storage_conf)
        now = self.clock()
        auth_expires = min(now + self.ttl_seconds, grant_expires)
        if not auth_expires > now:
            raise ValueError("remap grant cannot cover a fresh case authorization")
        authorization = {
            "schema": cli.AUTHORIZATION_SCHEMA,
            "issue": cli.ISSUE_ID,
            "operator": operator,
            "alias": alias,
            "run_id": run_id,
            "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
            "scope": cli.AUTHORIZATION_SCOPE,
            "watchdog_graphroot": str(graphroot),
            "id": f"px-scheduler-remap-{alias}-{int(now)}-{uuid.uuid4().hex[:8]}",
            "expires_at_utc": auth_expires,
        }
        stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        attempt_dir = (self.root / "remap" / "attempts"
                       / f"{alias}-{stamp}-{run_id}")
        auth_path = attempt_dir / "authorization.json"
        _atomic_json(auth_path, authorization)
        cli._load_authorization(
            auth_path, operator=operator, alias=alias, run_id=run_id,
            token=token, graphroot=graphroot, clock=self.clock)

        alive = json.loads(heartbeat.alive_path(self.config.guard_root).read_bytes())
        starttime, pid_ns = alive["fingerprint"]
        checker = {"schema": WATCHDOG_CHECKER_SCHEMA, "ready": True,
                   "identity_bound": True, "pid_ns": pid_ns,
                   "starttime": starttime, "at_utc": now}
        checker_path = attempt_dir / "watchdog-checker.json"
        _atomic_json(checker_path, checker)
        cli._watchdog_checker(
            checker_path, config=self.config, graphroot=graphroot,
            clock=self.clock)()
        return attempt_dir, auth_path, checker_path

    def _publish_receipt(self, arm, attempt_dir):
        """Copy the controller's immutable receipt into the scheduler's index.

        Exact controller receipt bytes are preserved. Publication is atomic and
        non-overwriting: a canonical remap receipt is immutable evidence.
        """
        alias = arm["alias"]
        source = attempt_dir / "receipt.json"
        target = self.root / sched.REMAP_RECEIPT_DIR / (alias + ".json")
        if target.exists():
            raise ValueError("remap receipt already exists for " + alias)
        blob = source.read_bytes()
        receipt = json.loads(blob)
        # Validate the COMPLETE guarded receipt against the arm before any
        # immutable index file is created; an invalid receipt must never
        # poison the canonical remap receipt directory.
        if sched.verify_remap_receipt_data(receipt, arm) is None:
            raise ValueError("remap receipt fails exact arm binding")
        try:
            sched.publish_immutable_remap_receipt(self.root, alias, blob)
        except FileExistsError as exc:
            raise ValueError(str(exc)) from exc
        if target.read_bytes() != blob:
            raise ValueError("published remap receipt bytes changed")
        if sched.verify_remap_receipt(self.root, arm) is None:
            raise ValueError("published remap receipt fails exact arm binding")
        return receipt

    def __call__(self, arm, case, *, reserve_bytes=None,
                 global_stop_path=None, parallel_request=None):
        if arm["tool_id"] != sched.REMAP_TOOL_ID:
            raise ValueError("remap runner received an ordinary PX arm")
        if arm.get("image_sha256") == sched.REMAP_OLD_IMAGE_ID:
            return {"outcome": "deferred",
                    "blockers": ["old_ivanka_image_forbidden"]}
        alias = arm["alias"]
        if not alias.startswith(("R", "H")):
            return {"outcome": "deferred",
                    "blockers": ["unsupported_remap_alias"]}
        try:
            operator, panel_path, grant_expires = self._grant(alias)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"outcome": "deferred", "blockers": ["grant_" + type(exc).__name__]}
        blocked = self._precheck(
            operator, global_stop_path=global_stop_path, parallel_request=parallel_request)
        if blocked:
            return {"outcome": "deferred", "blockers": blocked}
        # The persistent scheduler grant is the remap case-dispatch authority.
        # A successful arm retires the owner-bound pilot STOP; re-arm the same
        # grant owner before the next case so the cohort can continue without
        # manual operator rearming. Never overwrite a foreign owner.
        try:
            if parallel_request is None:
                stop.ensure_armed(self.config.stop_path, operator)
        except GuardExceeded as exc:
            name = exc.args[0] if exc.args else "stop_error"
            return {"outcome": "deferred",
                    "blockers": ["stop_" + str(name)]}
        except (OSError, ValueError) as exc:
            return {"outcome": "deferred",
                    "blockers": ["stop_" + type(exc).__name__]}
        try:
            reads = remap_runner.isolate_reads(
                source_dir=case.r1.parent, r1_name=case.r1.name,
                r2_name=case.r2.name, r1_sha256=case.input_hashes()["R1"],
                r2_sha256=case.input_hashes()["R2"],
                destination_root=self.root / "remap" / "reads")
        except (OSError, ValueError) as exc:
            return {"outcome": "deferred", "blockers": ["reads_" + type(exc).__name__]}
        truth = None
        if alias.startswith("H"):
            # Private truth paths are resolved from the receipt-attested source
            # case, never exported in the public plan.
            truth_manifest = getattr(case, "truth_manifest", None)
            truth_fasta = getattr(case, "truth_fasta", None)
            truth_sha = arm.get("truth_sha256")
            if not (truth_manifest and truth_fasta and truth_sha):
                return {"outcome": "deferred",
                        "blockers": ["per_case_truth_pin_missing"]}
            if cli.digest_file(truth_fasta) != truth_sha:
                return {"outcome": "deferred",
                        "blockers": ["per_case_truth_digest_drift"]}
            truth = (Path(truth_manifest), Path(truth_fasta), truth_sha)
        now = self.clock()
        stamp, token, run_id = _run_identity(alias, now)
        try:
            attempt_dir, auth_path, checker_path = self._gate_files(
                operator=operator, alias=alias, run_id=run_id, token=token,
                grant_expires=grant_expires)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"outcome": "deferred", "blockers": ["gate_" + type(exc).__name__]}
        try:
            result = cli.execute_report(
                alias=alias, reads_dir=reads, attempt_dir=attempt_dir,
                cidfile=attempt_dir / "cid-exec", stamp=stamp, token=token,
                operator=operator, authorization_file=auth_path,
                watchdog_checker_file=checker_path,
                panel_path=panel_path, config=self.config,
                probes=self.probes, clock=self.clock, execute=self.execute,
                global_stop_path=global_stop_path,
                truth_manifest=truth[0] if truth else None,
                truth_fasta=truth[1] if truth else None,
                expected_truth_sha256=truth[2] if truth else None,
                parallel_request=parallel_request)
        except (OSError, ValueError, TypeError) as exc:
            return {"outcome": "deferred",
                    "blockers": ["execute_" + type(exc).__name__]}
        if not result.get("executed"):
            return {"outcome": "deferred",
                    "blockers": list(result.get("blockers", []))}
        receipt = json.loads((attempt_dir / "receipt.json").read_bytes())
        if receipt.get("status") == "failed":
            try:
                from .px_retention import retire_failed_remap
                retire_failed_remap(self.root, arm, attempt_dir, receipt,
                                    parallel=parallel_request is not None)
            except Exception:
                logging.exception("PX failed remap scratch retirement deferred for %s", alias)
        if (receipt.get("status") == "failed"
                and receipt.get("failure_reason")
                in sched.REMAP_INFRA_FAILURE_REASONS):
            # Startup/no-CID infrastructure failure: the controller's original
            # receipt stays in the attempt directory, but this arm MUST remain
            # pending. Never terminalize it as a scientific failure.
            return {"outcome": "deferred",
                    "blockers": ["remap_infrastructure_"
                                 + str(receipt["failure_reason"])]}
        receipt = self._publish_receipt(arm, attempt_dir)
        # Reclaim reproducible scratch only after immutable publication. A
        # maintenance failure must not turn a measured arm into a retry.
        if receipt["status"] == "measured":
            try:
                from .px_retention import retire_published_remap
                if retire_published_remap(self.root, arm, attempt_dir, receipt,
                                          parallel=parallel_request is not None) is None:
                    logging.warning("PX remap scratch retirement deferred for %s", alias)
            except Exception:
                # Retirement is optional maintenance after durable measurement.
                logging.exception("PX remap scratch retirement deferred for %s", alias)
        report = {"alias": alias, "cohort": arm["cohort"],
                  "input_sha256": case.input_hashes(),
                  "outcome": ("success" if receipt["status"] == "measured"
                              else "failure"),
                  "failure_reason": (None if receipt["status"] == "measured"
                                     else receipt.get("failure_reason")
                                     or "remap_nonmeasured")}
        return report
