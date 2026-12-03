"""Gated front-end that drives the inert PX planner through the guarded launcher.

No process is created here. Each arm is delegated to a callable runner that must
be the PR411 exclusive single-worker launcher. The supervisor is inert until an
image-agent handoff is attested and tests have passed, so importing this module
can never start a competing benchmark worker.
"""
import fcntl
import hashlib
import json
import logging
import os
import time
from collections import deque
from pathlib import Path

from . import exploratory_policy
from . import px_cohort_scheduler as sched
from . import px_disk_retry_admission as disk_admission
from . import px_retry_authorization as authz
from . import px_terminal_recovery as terminal_recovery

HANDOFF_SCHEMA = "ivanka.px.supervisor.handoff.v1"
PX_BOARD = "V9roZ0y80gjXs7WrOCgNbH-moral"
IMAGE_AGENT = "1D79tewyrbAaSBjpKyQzmY-curtis"
STOP_FILE = "STOP"


class HandoffRequired(Exception):
    """Raised whenever execution is attempted before eligibility is proven."""


def handoff_path(root, tool):
    return Path(root) / "handoff" / (tool + ".json")


def make_handoff(root, registry, tool):
    """Write a handoff only from verified image AND two-cohort pilot receipts."""
    data = exploratory_policy.checked(registry)
    item = next(x for x in data["candidates"] if x["id"] == tool)
    if not exploratory_policy.eligible(data, tool):
        raise HandoffRequired("tool has no certified pilot/image proof")
    bound = dict(item, adapter_commit=data["adapter_branch_commits"][tool])
    if not exploratory_policy.verified_receipt(
            bound, item.get("image_evidence"), "image"):
        raise HandoffRequired("image receipt is not source-bound")
    pilot = item.get("pilot_evidence")
    if not exploratory_policy.verified_receipt(bound, pilot, "pilot"):
        # An image receipt alone proves no pilot: tests_passed must never be
        # asserted from it. Both cohorts need their own attested receipt.
        raise HandoffRequired("no SHA-verified two-cohort pilot evidence")
    record = {"schema": HANDOFF_SCHEMA, "tool_id": tool, "board": PX_BOARD,
              "agent": IMAGE_AGENT, "tests_passed": True,
              "image_sha256": item["image_sha256"],
              "image_receipt_sha256": item["image_evidence"]["sha256"],
              "pilot_receipt_sha256": pilot["sha256"]}
    path = handoff_path(root, tool)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
    return path


def verify_handoff(root, registry, tool, *, provenance_root=None):
    """Refuse to run unless board, agent, tests and image proof all agree."""
    path = handoff_path(root, tool)
    try:
        if not path.is_file() or path.is_symlink():
            return False
        # A handoff being written concurrently is simply not certified yet;
        # it must not stop unrelated runnable tools.
        record = json.loads(path.read_bytes())
    except (OSError, ValueError, UnicodeError):
        return False
    if (record.get("schema") != HANDOFF_SCHEMA
            or record.get("tool_id") != tool
            or record.get("board") != PX_BOARD
            or record.get("agent") != IMAGE_AGENT
            or record.get("tests_passed") is not True):
        return False
    data = exploratory_policy.checked(registry, provenance_root=provenance_root)
    if not exploratory_policy.cohort_eligible(data, tool):
        return False
    item = next(x for x in data["candidates"] if x["id"] == tool)
    evidence = item.get("image_evidence")
    pilot = item.get("pilot_evidence")
    if (not isinstance(evidence, dict)
            or record.get("image_sha256") != item["image_sha256"]
            or record.get("image_receipt_sha256") != evidence.get("sha256")
            or not isinstance(pilot, dict)
            or record.get("pilot_receipt_sha256") != pilot.get("sha256")):
        return False
    bound = dict(item, adapter_commit=data["adapter_branch_commits"][tool])
    if not exploratory_policy.verified_receipt(
            bound, evidence, "image", provenance_root):
        return False
    return exploratory_policy.verified_receipt(
        bound, pilot, "pilot", provenance_root)


def eligibility_fingerprint(root, registry):
    """Digest only the small inputs that can make a new tool runnable.

    Rebuilding the 662-arm plan on every arm would be an unbounded rehash.
    Handoffs, the registry and the opt-in remap registry are the only eligible
    sources of mid-run eligibility changes; receipts are arm-level evidence and
    are verified when a real replan happens.
    """
    digest = hashlib.sha256()
    inputs = [Path(registry)]
    handoff_dir = Path(root) / "handoff"
    if handoff_dir.is_dir():
        inputs.extend(sorted(handoff_dir.glob("*.json")))
    inputs.append(sched.remap_registry_path(Path(root)))
    for path in inputs:
        if path.is_file() and not path.is_symlink():
            digest.update(str(path.name).encode())
            try:
                payload = path.read_bytes()
            except (OSError, ValueError):
                # A handoff/registry being renamed is a transient boundary,
                # not a crash: the next successful read changes the digest and
                # triggers a clean replan from receipts.
                payload = b"<transient>"
            digest.update(payload)
    return digest.hexdigest()


class _Pending(list):
    """Pending arms with generic dispatch feedback."""

    dispatch_state = None


def balanced_pending(plan, pending):
    """Catch up by aggregate and cohort completion, with neutral tie order.

    Every fourth dispatch selects the next-most-behind runnable peer.
    An arm that cannot run is deferred uniformly, irrespective of method;
    reconsider it after progress by another arm, never in a busy loop.
    """
    from fractions import Fraction
    state = getattr(pending, "dispatch_state", None)
    if state is None:
        state = {}
        try:
            pending.dispatch_state = state
        except AttributeError:
            pass
    # All methods use the same scheduling rules. The plan order only
    # supplies a stable tie order; additional eligible methods come from
    # the pending roster rather than an assembler-specific constant.
    tools = list(dict.fromkeys([*plan["tools"],
                               *(arm["tool_id"] for arm in pending)]))
    expected = plan.get("expected_counts", sched.EXPECTED_COUNTS)
    keys = [(cohort, tool) for cohort in sched.COHORTS for tool in tools]
    queues = {key: deque() for key in keys}
    for arm in pending:
        queues[(arm["cohort"], arm["tool_id"])].append(arm)
    deferred = {}
    total_expected = sum(expected.values())
    previous = None

    def outstanding(key):
        return len(queues[key]) + sum(
            (a["cohort"], a["tool_id"]) == key for a in deferred.values())

    def tool_completed(tool):
        return sum(expected[c] - outstanding((c, tool)) for c in sched.COHORTS)

    while True:
        feedback = state.pop("feedback", None)
        if feedback is not None:
            arm, result = feedback
            key = (arm["cohort"], arm["tool_id"])
            if result == "stopped":
                return
            if result == "deferred":
                if previous is not arm:
                    # Initial feedback can mark an already queued arm.
                    queues[key] = deque(a for a in queues[key] if a is not arm)
                deferred[id(arm)] = arm
            else:
                for retry in deferred.values():
                    queues[(retry["cohort"], retry["tool_id"])].append(retry)
                deferred.clear()
        active = [key for key in keys if queues[key]]
        if not active:
            return
        ranked = sorted(active, key=lambda k: (
            Fraction(tool_completed(k[1]), total_expected),
            Fraction(expected[k[0]] - outstanding(k), expected[k[0]])))
        by_tool = {}
        for key in ranked:
            by_tool.setdefault(key[1], key)
        laggards = list(by_tool)
        phase = sum(tool_completed(tool) for tool in tools) % 4
        chosen = laggards[1] if len(laggards) > 1 and phase == 3 else laggards[0]
        previous = queues[by_tool[chosen]].popleft()
        yield previous


class BackgroundSupervisor:
    """Sequential, resumable driver. ``runner`` is the guarded launcher adapter."""

    def __init__(self, registry, baseline, source, root, runner,
                 reserve_bytes=1024**3, clock=time.monotonic, sleep=time.sleep,
                 diagnostics=None, retain=None, scorer=None, scorer_sha=None,
                 disk_retry_extra_bytes=disk_admission.DEFAULT_EXTRA_BYTES,
                 remap_runner=None):
        self.registry = Path(registry)
        self.baseline = json.loads(Path(baseline).read_text())
        self.source, self.root = source, Path(root)
        self.runner = runner
        self.reserve_bytes = reserve_bytes
        self.disk_retry_extra_bytes = disk_retry_extra_bytes
        self.disk_retry_reserve_bytes, self.disk_retry_unavailable_reason = (
            disk_admission.retry_reservation_or_reason(
                reserve_bytes, disk_retry_extra_bytes))
        self.remap_runner = remap_runner
        self.clock, self.sleep = clock, sleep
        self.diagnostics = diagnostics
        self.retain = retain
        self.scorer = scorer
        self.scorer_sha = scorer_sha
        if not sched.MIN_RESERVE <= reserve_bytes <= sched.MAX_RESERVE:
            raise ValueError("PX supervisor reservation must be 1-4 GiB")

    def start(self, *, armed=False):
        """Stay inert without explicit, verified handoff and arming."""
        if not armed:
            raise HandoffRequired("supervisor is inert until armed")
        # Close any reservation whose one-shot invocation already recorded a
        # terminal outcome. Blocked reservations defer; peers keep running.
        # This reuses the existing worker lock and lease journal, not a second
        # scheduler or a new coordination gate.
        terminal_recovery.consume_records(self.root)
        plan = sched.build_plan(self.registry, self.source, self.root)
        # Only tools whose handoff is currently certified may run. A partial
        # registry/handoff update must not stop unrelated runnable tools, and a
        # changed image pin cannot keep dispatching old queued arms.
        runnable = frozenset(tool for tool in plan["tools"]
                             if verify_handoff(self.root, self.registry, tool))
        remap_ready = bool(self.remap_runner is not None
                           and callable(getattr(self.remap_runner, "ready", None))
                           and self.remap_runner.ready())
        if not runnable and not remap_ready:
            raise HandoffRequired("no verified image-agent handoff")
        dispatchable = runnable | ({sched.REMAP_TOOL_ID} if remap_ready else set())
        pending = _Pending(arm for arm in sched.resume(plan, self.root)
                           if arm["tool_id"] in dispatchable)
        pending.dispatch_state = {}
        completed, deferred = [], []
        stopped = replan = False
        dispatch_state = pending.dispatch_state
        fingerprint = eligibility_fingerprint(self.root, self.registry)
        for arm in balanced_pending(plan, pending):
            if self._stopped():
                stopped = True
                break
            outcome = self._run_arm(arm, plan, completed)
            # Natural arm boundary: retire any terminal reservation whose
            # owner invocation is finished. Blocked ones defer without
            # stopping unrelated runnable arms.
            terminal_recovery.consume_records(self.root)
            dispatch_state["feedback"] = (arm, outcome)
            if outcome == "stopped":
                # The inner drain boundary may have observed a STOP that the
                # owner retired before control returned here. Remember it so
                # no later arm is dispatched and the status stays stopped.
                stopped = True
                break
            if outcome == "deferred":
                rid = sched.receipt_id(arm)
                if rid not in deferred:
                    deferred.append(rid)
            if eligibility_fingerprint(self.root, self.registry) != fingerprint:
                # Natural boundary: stop dispatching the old plan. The service
                # restarts from verified receipts with the current registry and
                # handoffs; receipts, not this in-memory queue, are authority.
                replan = True
                break
        status = ("stopped" if (stopped or self._stopped()) else
                  "replan" if replan else
                  "deferred" if deferred else "idle" if not pending else "advanced")
        return {"status": status, "completed": completed, "deferred": deferred,
                "remaining": len(pending) - len(completed)}

    def _dispatch_reserve(self, arm, attempt):
        """Extra headroom for disk_stop retries; base reserve otherwise.

        The larger reservation is checked again under the actual launcher lock
        by passing it to the guarded runner/operate path before any child spawn.
        """
        prior = sched.verify_receipt(self.root, arm)
        if not (attempt > 1 and isinstance(prior, dict)
                and prior.get("failure_reason") == "disk_stop"):
            return self.reserve_bytes, None
        if self.disk_retry_reserve_bytes is None:
            return None, {
                "schema": disk_admission.ADMISSION_SCHEMA,
                "action": "defer",
                "base_reservation_bytes": self.reserve_bytes,
                "extra_headroom_bytes": 0,
                "proposed_reservation_bytes": None,
                "reason": self.disk_retry_unavailable_reason,
            }
        decision = disk_admission.evaluate(
            self.registry, self.baseline, self.root, self.reserve_bytes,
            extra_bytes=self.disk_retry_extra_bytes)
        if decision["action"] != "retry":
            return None, decision
        return self.disk_retry_reserve_bytes, decision

    def _locked_admit(self, reserve_bytes):
        """Recheck admission under the same worker lock used by operate()."""
        lock_path = self.root / ".global-worker.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            sched.admit_arm(self.registry, self.baseline, self.root,
                            reserve_bytes)

    def _stopped(self):
        """Read the owner-bound drain sentinel at a single narrow boundary."""
        return (self.root / STOP_FILE).is_file()

    def _run_runner(self, arm, case, reserve_bytes, *, parallel_request=None):
        # The reservation is part of the guarded execution contract. An
        # exception may occur after side effects; never retry an invocation
        # by changing its signature or dropping its admitted reservation.
        extra = {} if parallel_request is None else {"parallel_request": parallel_request}
        return self.runner(arm, case, reserve_bytes=reserve_bytes, **extra)

    def _run_arm(self, arm, plan, completed, *, parallel_request=None, retry_prepared=False):
        existing = sched.verify_receipt(self.root, arm)
        first = 1 if existing is None else existing.get("attempt", 1) + 1
        for attempt in range(first, sched.AUTHORIZED_EXTRA_ATTEMPT + 1):
            if attempt > sched.MAX_INFRA_ATTEMPTS:
                if self._stopped():
                    # A drain armed after a previous terminal outcome is not
                    # a completed arm. Leave the retry authorization untouched
                    # and report the explicit boundary to the caller.
                    return "stopped"
                if authz.verify(self.root, arm) is None:
                    break
            prior = sched.verify_receipt(self.root, arm)
            dispatch_reserve, disk_decision = self._dispatch_reserve(arm, attempt)
            if dispatch_reserve is None:
                if prior is not None:
                    disk_admission.record_deferred(
                        self.root, arm, disk_decision, prior=prior)
                    logging.warning("PX disk_stop retry deferred for %s: %s",
                                    sched.receipt_id(arm),
                                    disk_decision["reason"])
                return "deferred"
            if prior is not None:
                # Every dispatch after a failure, including resume after STOP
                # or a rejected admission, must archive the failed output first.
                if not retry_prepared and not self._prepare_retry(arm, prior, attempt - 1):
                    return "stopped" if self._stopped() else "deferred"
            # Pre-lock admission is fail-closed; the guarded runner rechecks the
            # same reservation under the actual worker lock before spawn.
            sched.admit_arm(self.registry, self.baseline, self.root,
                            dispatch_reserve)
            case_alias = ("PX-" + arm["alias"]
                          if arm.get("tool_id") == sched.REMAP_TOOL_ID
                          else arm["alias"])
            case = self.source.case(arm["cohort"], case_alias)
            if arm.get("tool_id") == sched.REMAP_TOOL_ID:
                from types import SimpleNamespace
                truth_manifest = truth_fasta = None
                if arm["cohort"] == "synthetic":
                    case_dir = case.r1.parent.parent
                    if case.source_id != arm.get("source_id"):
                        raise ValueError("remap truth source identity drift")
                    truth_manifest = case_dir / "manifest.json"
                    truth_fasta = case_dir / "hidden-truth" / "haplotypes.fasta"
                case = SimpleNamespace(alias=arm["alias"],
                                       cohort=arm["cohort"],
                                       r1=case.r1, r2=case.r2,
                                       input_hashes=case.input_hashes,
                                       truth_manifest=truth_manifest,
                                       truth_fasta=truth_fasta)
            if dispatch_reserve != self.reserve_bytes and parallel_request is None:
                # Extra disk_stop headroom must be verified under the actual
                # worker lock before claim/spawn; fail closed before consuming
                # any one-shot authorization.
                self._locked_admit(dispatch_reserve)
            # Drain boundary: a STOP may be armed after the pre-loop check,
            # during admission/case resolution, or while the optional
            # under-lock re-admission runs. Recheck immediately before
            # consuming a one-shot authorization or dispatching any child.
            # This is an advisory-filesystem check outside the launcher lock;
            # a STOP armed in the remaining subsecond window before operate()
            # takes that lock is a documented residual race, not a reason to
            # weaken the dispatch contract here.
            if self._stopped():
                return "stopped"
            if attempt > sched.MAX_INFRA_ATTEMPTS and parallel_request is not None:
                # One-shot extra authorizations remain an exclusive maintenance
                # operation until admission and consumption are one transaction.
                return "deferred"
            if attempt > sched.MAX_INFRA_ATTEMPTS:
                # Consume the one-shot durably before any child can spawn; an
                # interrupted dispatch must not be dispatchable again.
                authz.claim(self.root, arm)
            if arm.get("tool_id") == sched.REMAP_TOOL_ID:
                if self.remap_runner is None:
                    return "deferred"
                if self._stopped():
                    return "stopped"
                extra = {} if parallel_request is None else {"parallel_request": parallel_request}
                report = self.remap_runner(
                    arm, case,
                    global_stop_path=str(self.root / STOP_FILE), **extra)
                if (not isinstance(report, dict)
                        or report.get("outcome") not in ("success", "failure")):
                    logging.warning("PX remap %s deferred: %s", arm["alias"],
                                    report.get("blockers", []) if isinstance(report, dict)
                                    else "invalid runner report")
                    return "deferred"
                completed.append(sched.receipt_id(arm))
                if parallel_request is None:
                    sched.write_checkpoint(self.root, plan, completed)
                return
            report = self._run_runner(arm, case, dispatch_reserve, parallel_request=parallel_request)
            receipt = self._record(arm, report)
            # Publish observed RAM for EVERY terminal arm, including failures;
            # a null measurement remains null rather than being fabricated.
            sched.write_resource(self.root, arm, receipt)
            # Retire each exact terminal failure before any retry can move
            # its tree. Unproven teardown is deliberately left untouched.
            if receipt.get("outcome") == "failure":
                self._retire_terminal(arm, receipt, report, parallel_request)
            retryable = (receipt.get("outcome") == "failure"
                         and receipt.get("failure_reason")
                         in sched.INFRASTRUCTURE_FAILURE_REASONS)
            authorized = (retryable
                          and receipt.get("attempt") == sched.MAX_INFRA_ATTEMPTS
                          and authz.verify(self.root, arm) is not None)
            if ((retryable and attempt < sched.MAX_INFRA_ATTEMPTS) or authorized):
                if parallel_request is not None:
                    return "retry"
                if not (self.root / STOP_FILE).is_file():
                    continue
            self._posthoc(arm, case, receipt)
            if receipt.get("outcome") == "success":
                self._retire_terminal(arm, receipt, report, parallel_request)
            completed.append(sched.receipt_id(arm))
            if parallel_request is None:
                sched.write_checkpoint(self.root, plan, completed)
                self._retire_superseded(arm, receipt)
            return
        completed.append(sched.receipt_id(arm))
        if parallel_request is None:
            sched.write_checkpoint(self.root, plan, completed)

    def _retire_terminal(self, arm, receipt, report, parallel_request):
        if not report.get("retention_container_id"):
            return
        from .px_retention import retire_finished_arm
        try:
            retire_finished_arm(self.root, arm, receipt, report,
                                parallel=parallel_request is not None)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            # A durable terminal result is not invalidated by maintenance.
            logging.warning("PX scratch retirement deferred: %s", exc)

    def _retire_superseded(self, arm, receipt):
        if receipt.get("attempt") != 2:
            return
        from .px_attempt_retention import retire, DELETE_MODE
        name = f"{arm['tool_id']}-{arm['alias']}.attempt-001"
        try:
            result = retire(self.root, apply=True, only=name, mode=DELETE_MODE)
            if result["skipped"]:
                logging.warning("PX attempt scratch deletion deferred: %s", result["skipped"])
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            # A cleanup refusal must not invalidate a terminal scientific
            # receipt or block subsequent arms. The operator can retry it.
            logging.warning("PX attempt scratch deletion deferred: %s", exc)

    def _prepare_retry(self, arm, prior, expected_attempt):
        """Fail closed unless the prior receipt authorizes exactly this retry."""
        if prior.get("attempt") != expected_attempt:
            raise ValueError("prior receipt is not the dispatch being retried")
        if (prior.get("outcome") != "failure"
                or prior.get("failure_reason")
                not in sched.INFRASTRUCTURE_FAILURE_REASONS):
            raise ValueError("prior terminal receipt is not a retryable failure")
        if (prior.get("attempt") == sched.MAX_INFRA_ATTEMPTS
                and authz.verify(self.root, arm) is None):
            raise ValueError("exhausted PX attempt is not authorized")
        if prior.get("attempt") >= sched.AUTHORIZED_EXTRA_ATTEMPT:
            raise ValueError("no further attempts beyond the authorized retry")
        # Moving an output directory is unsafe while an earlier invocation
        # may still write to its mounted tree. Use the existing worker lock
        # and durable lease reconciliation before touching any attempt bytes.
        from fail_closed_guard import lease, store
        from fail_closed_guard.errors import GuardExceeded
        with (self.root / ".global-worker.lock").open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            if self._stopped():
                return False
            try:
                active = [e for e in lease.latest(lease.events(self.root)).values()
                          if e.get("state") not in lease.CLOSED]
                if active:
                    env = store.pin_env(os.environ, storage_conf=self.root / "storage.conf")
                    graphroot = Path(self.baseline["image_store"]) / "store"
                    store.verify_namespace(env, graphroot)
                    if lease.reconcile(self.root, env)["blocked"]:
                        return False
                    if any(e.get("state") not in lease.CLOSED
                           for e in lease.latest(lease.events(self.root)).values()):
                        return False
            except (OSError, ValueError, TypeError, GuardExceeded):
                return False
            if self._stopped():
                return False
            self._preserve_attempt(arm, expected_attempt)
            return True

    def _preserve_attempt(self, arm, attempt):
        output = self.root / "outputs" / (arm["tool_id"] + "-" + arm["alias"])
        archive = (self.root / "outputs" / "attempts"
                   / (arm["tool_id"] + "-" + arm["alias"]
                      + f".attempt-{attempt:03d}"))
        if output.is_symlink() or archive.is_symlink() or archive.parent.is_symlink():
            raise ValueError("attempt output or archive is a symbolic link")
        if archive.exists() and not archive.is_dir():
            raise ValueError("preserved attempt is not a directory")
        if not output.exists():
            return
        if not output.is_dir():
            raise ValueError("canonical output is not a directory")
        if archive.exists():
            # The previous dispatch may have already archived the failed
            # attempt and then recreated an empty canonical directory before
            # admission/spawn failed. Reuse ONLY that empty directory. Neither
            # path is modified; any actual bytes remain an ambiguous conflict.
            if not any(output.iterdir()):
                return
            raise ValueError("attempt output already preserved")
        archive.parent.mkdir(parents=True, exist_ok=True)
        output.rename(archive)

    def _posthoc(self, arm, case, receipt):
        if receipt.get("outcome") != "success":
            return
        if self.diagnostics is not None:
            self.diagnostics(self.root, arm, case, receipt)
            if self.retain is not None:
                self.retain(self.root, arm, case, receipt)
            return
        if self.retain is not None:
            self.retain(self.root, arm, case, receipt)
            return
        from .px_execution import posthoc_extract_and_retain
        posthoc_extract_and_retain(self.root, arm, case, receipt,
                                   scorer=self.scorer,
                                   scorer_sha=self.scorer_sha)

    def _record(self, arm, report):
        if not isinstance(report, dict) or report.get("outcome") not in (
                "success", "failure"):
            raise ValueError("guarded runner returned no terminal outcome")
        if (report.get("alias") != arm["alias"]
                or report.get("cohort") != arm["cohort"]
                or report.get("input_sha256") != arm["input_sha256"]):
            # A result from another case must never be attributed to this
            # canonical alias, even when read digests happen to be equal.
            raise ValueError("guarded runner report does not match dispatched case")
        failure = report.get("failure_reason")
        if report["outcome"] == "failure" and failure not in sched.FAILURE_REASONS:
            raise ValueError("runner failure reason is not classified")
        return sched.record_outcome(
            self.root, arm, report.get("output_path"), report["outcome"],
            seconds=report.get("seconds"), peak_rss=report.get("peak_rss"),
            failure_reason=failure,
            runner_receipt_sha256=report.get("runner_receipt_sha256"),
            runner_attestation=report)
