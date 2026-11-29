"""Read-only attribution for an external soft-RSS SIGTERM on a PX pilot arm.

This module never writes to a receipt, guard checkout, registry, checkpoint,
frozen data or live control. It requires source-attested child PID / command
hash for the independent guard event and fails closed unless every binding is
exact. It deliberately refuses to classify an event at or above the 4 GB hard
memory limit: the reviewed soft trip is 3.7 GB, not a >4 GB claim.
"""
import argparse
import hashlib
import json
from pathlib import Path

SCHEMA = "ivanka.px.external-soft-rss-attribution.v1"
GUARD_EVENT_SCHEMA = "ivanka.observable-memory-guard.v1"
WATCHDOG_SCHEMA = "ivanka.watchdog-evidence.v1"
CASE_RECEIPT_SCHEMA = "ivanka.px.case.receipt.v1"
SOFT_TRIP = 3_700_000_000
HARD_LIMIT = 4_000_000_000
GUARD_ACTION = "SIGTERM"
NEW_GUARD_ACTIONS = frozenset(("teardown", "kill", "sigterm", "enforce"))
NEW_GUARD_REASONS = frozenset(("rss_limit", "memory_limit", "wall_limit",
                               "disk_limit", "disk_stop"))
HEX64 = __import__("re").compile(r"^[a-f0-9]{64}$")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_bytes())


def read_jsonl(path):
    rows = []
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError as exc:
            raise ValueError("malformed JSONL line " + str(number)) from exc
    return rows


def _require_hex(value, name):
    if not isinstance(value, str) or not HEX64.fullmatch(value):
        raise ValueError("invalid " + name)
    return value


def guard_event(events, *, observed_pid, command_sha256, start_utc, end_utc):
    """Return the single exact old-guard SIGTERM event in the run window."""
    _require_hex(command_sha256, "guard command sha256")
    matches = []
    for event in events:
        if event.get("schema") != GUARD_EVENT_SCHEMA:
            continue
        if event.get("pid") != observed_pid:
            continue
        if event.get("command_sha256") != command_sha256:
            continue
        if event.get("action") != GUARD_ACTION:
            continue
        if event.get("soft_trip_bytes") != SOFT_TRIP:
            continue
        if event.get("memory_max_bytes") != HARD_LIMIT:
            continue
        observed = event.get("observed_utc")
        rss = event.get("rss_tree_bytes")
        if not isinstance(observed, (int, float)) or not isinstance(rss, int):
            continue
        if not start_utc - 5 <= observed <= end_utc + 5:
            continue
        if rss < SOFT_TRIP or rss > HARD_LIMIT:
            continue
        matches.append(event)
    if len(matches) != 1:
        raise ValueError("ambiguous or missing independent soft-RSS event")
    return matches[0]


def watchdog_quiet(rows, *, cid, start_utc, end_utc):
    """Fail closed if the new exact-CID guard recorded a kill/teardown."""
    for row in rows:
        if row.get("schema") != WATCHDOG_SCHEMA or row.get("cid") != cid:
            continue
        observed = row.get("at_utc")
        if not isinstance(observed, (int, float)):
            raise ValueError("watchdog row lacks a valid timestamp")
        if not start_utc - 5 <= observed <= end_utc + 5:
            continue
        if (row.get("action") in NEW_GUARD_ACTIONS
                or row.get("reason") in NEW_GUARD_REASONS):
            raise ValueError("new guard event present for exact CID")
    return True


def attribute(*, guard_log, watchdog_evidence, run_report, runner_log, timing,
              receipt, expected_alias, expected_image, expected_attempt,
              expected_guard_pid, expected_command_sha256,
              expected_receipt_sha256=None):
    """Bind retained evidence to one external soft-RSS SIGTERM attribution."""
    guard_rows = read_jsonl(guard_log)
    watchdog_rows = read_jsonl(watchdog_evidence)
    run = read_json(run_report)
    clock = read_json(timing)
    case = read_json(receipt)
    log_sha = digest(runner_log)
    report_sha = digest(run_report)
    timing_sha = digest(timing)
    receipt_sha = digest(receipt)
    guard_sha = digest(guard_log)
    evidence_sha = {"guard_log": guard_sha, "watchdog_evidence": digest(watchdog_evidence),
                    "run_report": report_sha, "runner_log": log_sha,
                    "timing": timing_sha, "receipt": receipt_sha}
    if expected_receipt_sha256 is not None:
        _require_hex(expected_receipt_sha256, "expected receipt sha256")
        if receipt_sha != expected_receipt_sha256:
            raise ValueError("receipt digest drift")
    if case.get("schema") != CASE_RECEIPT_SCHEMA:
        raise ValueError("unknown case receipt schema")
    for field, expected in (("alias", expected_alias),
                            ("image_sha256", expected_image),
                            ("attempt", expected_attempt)):
        if case.get(field) != expected:
            raise ValueError("receipt " + field + " mismatch")
    if case.get("outcome") != "failure" or case.get("terminal") is not True:
        raise ValueError("receipt is not a terminal failure")
    if case.get("failure_reason") in ("disk_stop", "disk_limit"):
        raise ValueError("receipt already attributes a disk event")
    if case.get("runner_receipt_sha256") != log_sha or run.get("log_sha256") != log_sha:
        raise ValueError("runner log digest mismatch")
    cid = _require_hex(run.get("bound_cid"), "bound CID")
    guard_result = run.get("guard_result")
    if not isinstance(guard_result, dict):
        raise ValueError("run lacks guard result")
    natural = guard_result.get("natural_exit")
    if not isinstance(natural, dict) or natural.get("returncode") != 241:
        raise ValueError("exact-CID guard returncode is not Podman 241")
    if guard_result.get("kernel_enforcement") is not False:
        raise ValueError("kernel enforcement unexpectedly active")
    if run.get("status") != "failed" or run.get("exit_code") != 241:
        raise ValueError("run status does not match receipt")
    if clock.get("exit_code") != -15 or not isinstance(clock.get("seconds"), (int, float)):
        raise ValueError("in-container timing is not a raw SIGTERM")
    end_utc = run.get("recorded_utc")
    if not isinstance(end_utc, (int, float)):
        raise ValueError("run lacks recorded_utc")
    start_utc = end_utc - clock["seconds"]
    event = guard_event(guard_rows, observed_pid=expected_guard_pid,
                        command_sha256=expected_command_sha256,
                        start_utc=start_utc, end_utc=end_utc)
    watchdog_quiet(watchdog_rows, cid=cid, start_utc=start_utc, end_utc=end_utc)
    rss = event["rss_tree_bytes"]
    return {
        "schema": SCHEMA,
        "classification": "external_soft_rss_sigterm",
        "bound_cid": cid,
        "bound_pid": (guard_result.get("identity_observation", {})
                      .get("observed", {}).get("pid")),
        "guard_event_pid": event["pid"],
        "guard_command_sha256": event["command_sha256"],
        "observed_utc": event["observed_utc"],
        "run_started_utc": start_utc,
        "run_recorded_utc": end_utc,
        "rss_tree_bytes": rss,
        "soft_trip_bytes": SOFT_TRIP,
        "memory_max_bytes": HARD_LIMIT,
        "over_soft_trip_bytes": rss - SOFT_TRIP,
        "headroom_to_hard_limit_bytes": HARD_LIMIT - rss,
        "at_or_below_hard_limit": rss <= HARD_LIMIT,
        "raw_exit_code": clock["exit_code"],
        "podman_exit_code": run["exit_code"],
        "duration_seconds": clock["seconds"],
        "new_guard_quiet": True,
        "no_disk_event": True,
        "evidence_sha256": evidence_sha,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guard-log", required=True)
    parser.add_argument("--watchdog-evidence", required=True)
    parser.add_argument("--run-report", required=True)
    parser.add_argument("--runner-log", required=True)
    parser.add_argument("--timing", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--alias", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--attempt", required=True, type=int)
    parser.add_argument("--guard-pid", required=True, type=int)
    parser.add_argument("--guard-command-sha256", required=True)
    parser.add_argument("--receipt-sha256")
    args = parser.parse_args(argv)
    result = attribute(
        guard_log=args.guard_log, watchdog_evidence=args.watchdog_evidence,
        run_report=args.run_report, runner_log=args.runner_log,
        timing=args.timing, receipt=args.receipt,
        expected_alias=args.alias, expected_image=args.image,
        expected_attempt=args.attempt, expected_guard_pid=args.guard_pid,
        expected_command_sha256=args.guard_command_sha256,
        expected_receipt_sha256=args.receipt_sha256)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
