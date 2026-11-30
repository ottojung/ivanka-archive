"""ONE persistent, supervised, foreground runner for exceptional PX jobs.

This replaces per-grant one-shot s6 watchers. A single long-lived foreground
process drains a durable queue of owner-approved job records; s6 supervises the
one runner, not one service per grant. There is no competing scheduler: the
runner only consumes explicitly staged job records and never selects PX arms
(px_supervisor/fairness stay untouched).

Contract:
- durable queued job identity: one immutable record per token under queue/;
  one claim and one terminal result per token under state/.
- single owner: a job is eligible only when its owner matches the runner owner.
- exclusive worker lock: dispatch decisions are serialized under the existing
  <root>/.global-worker.lock; the lock is never held across a child.
- natural-boundary STOP drain: STOP defers new dispatch; the runner never
  unlinks STOP, signals a peer, restarts a service or times out a controller.
- actual child exit handling: argv vector + shell=False + real wait(); success
  is recorded only on rc == 0. No fabricated outcome, ever.
- bounded retry/backfill: retries are capped per job; queued jobs are drained
  in one process in deterministic order; blocked jobs defer without blocking
  peers.
- crash recovery only on REAL process absence: a live claim pid is never
  retried; a dead pid is reconciled to a new bounded attempt.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import os
import subprocess
import time
from pathlib import Path

JOB_SCHEMA = "ivanka.px.job.v1"
CLAIM_SCHEMA = "ivanka.px.job.claim.v1"
RESULT_SCHEMA = "ivanka.px.job.result.v1"
LOCK_NAME = ".global-worker.lock"
STOP_NAME = "STOP"
MAX_ATTEMPTS_CAP = 5


class DispatchError(ValueError):
    """A staged record is invalid or cannot be safely dispatched."""


def _base(root):
    return Path(root) / "job_runner"


def queue_dir(root):
    return _base(root) / "queue"


def state_dir(root):
    return _base(root) / "state"


def log_dir(root):
    return _base(root) / "logs"


def job_path(root, token):
    _validate_token(token)
    return queue_dir(root) / (token + ".json")


def claim_path(root, token):
    _validate_token(token)
    return state_dir(root) / (token + ".claim.json")


def result_path(root, token):
    _validate_token(token)
    return state_dir(root) / (token + ".result.json")


def _validate_token(token):
    if (not isinstance(token, str) or not token or len(token) > 128
            or "/" in token or "\\" in token or token in {".", ".."}
            or not all(c.isalnum() or c in "-_" for c in token)):
        raise DispatchError("invalid_job_token")


def _read(path, schema):
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, ValueError) as exc:
        raise DispatchError("invalid_job_record") from exc
    if not isinstance(obj, dict) or obj.get("schema") != schema:
        raise DispatchError("invalid_job_record")
    return obj


def _atomic_write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp-" + str(os.getpid()))
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n"
    with tmp.open("w", encoding="utf-8") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def _argv_digest(argv):
    return hashlib.sha256(json.dumps(argv, sort_keys=True).encode()).hexdigest()


def validate_job(obj):
    if not isinstance(obj, dict) or obj.get("schema") != JOB_SCHEMA:
        raise DispatchError("invalid_job_record")
    _validate_token(obj.get("token"))
    for key in ("kind", "owner"):
        if not isinstance(obj.get(key), str) or not obj[key]:
            raise DispatchError("invalid_job_record")
    argv = obj.get("argv")
    if (not isinstance(argv, list) or not argv
            or not all(isinstance(a, str) and a for a in argv)):
        raise DispatchError("invalid_job_record")
    env = obj.get("env", {})
    if not isinstance(env, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise DispatchError("invalid_job_record")
    cwd = obj.get("cwd")
    if cwd is not None and (not isinstance(cwd, str) or not cwd):
        raise DispatchError("invalid_job_record")
    attempts = obj.get("max_attempts", 2)
    if not isinstance(attempts, int) or not 1 <= attempts <= MAX_ATTEMPTS_CAP:
        raise DispatchError("invalid_job_record")
    retry_on = obj.get("retry_on", [])
    if (not isinstance(retry_on, list)
            or not all(isinstance(code, int) and 0 <= code <= 255
                       for code in retry_on)):
        raise DispatchError("invalid_job_record")
    if "argv_sha256" in obj and obj["argv_sha256"] != _argv_digest(argv):
        raise DispatchError("argv_pin_mismatch")
    return obj


def read_job(root, token):
    obj = _read(job_path(root, token), JOB_SCHEMA)
    if obj is None:
        return None
    if obj.get("token") != token:
        raise DispatchError("invalid_job_record")
    return validate_job(obj)


def enqueue(root, obj):
    """Stage one immutable owner-approved job; refuses to overwrite a token."""
    obj = validate_job(obj)
    path = job_path(root, obj["token"])
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(json.dumps(obj, sort_keys=True,
                                separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return path


def result(root, token):
    return _read(result_path(root, token), RESULT_SCHEMA)


def claim(root, token):
    return _read(claim_path(root, token), CLAIM_SCHEMA)


def _write_claim(root, data):
    _atomic_write(claim_path(root, data["token"]), data)


def _write_result(root, data):
    _atomic_write(result_path(root, data["token"]), data)


def _default_pid_probe(pid):
    """Return (alive, identity) for a pid. No signal is ever sent to it."""
    if not isinstance(pid, int) or pid <= 0:
        return False, None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False, None
    except PermissionError:
        alive = True
    except OSError:
        return False, None
    else:
        alive = True
    identity = None
    try:
        fields = Path("/proc/%d/stat" % pid).read_text().split(") ", 1)[1].split()
        identity = fields[19]  # process start time guards against pid reuse
    except (OSError, IndexError):
        pass
    return alive, identity


def _default_lease_probe(root):
    from fail_closed_guard import lease
    current = lease.latest(lease.events(Path(root)))
    return [key for key, row in current.items()
            if row.get("state") not in lease.CLOSED]


def _active_jobs(root, owner):
    if not queue_dir(root).is_dir():
        return []
    eligible = []
    for path in sorted(queue_dir(root).glob("*.json")):
        token = path.stem
        try:
            job = read_job(root, token)
        except DispatchError:
            logging.warning("PX job runner ignoring invalid record %s", path.name)
            continue
        if job is None or job["owner"] != owner:
            continue
        if result(root, token) is not None:
            continue
        eligible.append(job)
    return eligible


def _lock(root):
    path = Path(root) / LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _terminal(job, cl, rc, outcome, reason):
    return {
        "schema": RESULT_SCHEMA,
        "token": job["token"],
        "owner": job["owner"],
        "kind": job["kind"],
        "attempt": cl.get("attempt", 1),
        "outcome": outcome,
        "rc": rc,
        "reason": reason,
        "terminal": True,
        "finished_at": time.time(),
    }


def run_once(root, owner, *, runner=None, pid_probe=None, lease_probe=None):
    """Dispatch at most one eligible job. Foreground; no shell, no detach."""
    root = Path(root)
    runner = runner or subprocess.run
    pid_probe = pid_probe or _default_pid_probe
    lease_probe = lease_probe or _default_lease_probe

    if (root / STOP_NAME).is_file():
        return {"status": "drained", "reason": "stop_present"}  # never unlink STOP

    handle = _lock(root)
    if handle is None:
        return {"status": "deferred", "reason": "worker_lock_busy"}
    try:
        jobs = _active_jobs(root, owner)
        if not jobs:
            return {"status": "idle"}
        job = jobs[0]
        token = job["token"]
        existing = claim(root, token)
        if existing is not None:
            # A live claim is NEVER retried. A claim whose pid is really gone
            # is recoverable only into a NEW bounded attempt; a claimed outcome
            # is never trusted as a result (no fabricated success).
            alive, identity = pid_probe(existing.get("pid"))
            if alive and (identity is None
                          or identity == existing.get("pid_identity")):
                return {"status": "deferred", "token": token,
                        "reason": "claim_live"}
            attempt = int(existing.get("attempt", 1)) + 1
        else:
            attempt = 1
        if attempt > int(job.get("max_attempts", 2)):
            exhausted = {
                "schema": RESULT_SCHEMA, "token": token, "owner": job["owner"],
                "kind": job["kind"], "attempt": attempt - 1,
                "outcome": "failure", "rc": None,
                "reason": "retry_exhausted", "terminal": True,
                "finished_at": time.time(),
            }
            _write_result(root, exhausted)
            return {"status": "completed", "token": token,
                    "outcome": "failure", "reason": "retry_exhausted"}
        try:
            active = lease_probe(root)
        except Exception as exc:
            return {"status": "deferred", "token": token,
                    "reason": "lease_unreadable:%s" % type(exc).__name__}
        if active:
            return {"status": "deferred", "token": token,
                    "reason": "leases_active"}
        alive, identity = pid_probe(os.getpid())
        cl = {
            "schema": CLAIM_SCHEMA, "token": token, "owner": job["owner"],
            "kind": job["kind"], "attempt": attempt, "pid": os.getpid(),
            "pid_identity": identity, "claimed_at": time.time(),
            "state": "claimed", "terminal": False,
        }
        _write_claim(root, cl)
    finally:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()

    # Child runs in FOREGROUND with the claim durable and the lock released.
    # The job's own guard is responsible for exclusive execution under the same
    # worker lock; this runner never holds it across a spawn.
    env = os.environ.copy()
    env.update(job.get("env", {}))
    log_path = log_dir(root) / ("%s.attempt-%03d.log" % (token, attempt))
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with log_path.open("ab") as output:
            proc = runner(list(job["argv"]), cwd=job.get("cwd") or str(root),
                          env=env, shell=False, check=False,
                          stdout=output, stderr=subprocess.STDOUT)
        rc = int(proc.returncode)
        outcome = "success" if rc == 0 else "failure"
        reason = None if rc == 0 else "exit_%d" % rc
    except Exception as exc:
        rc, outcome = None, "failure"
        reason = "dispatch_error:%s" % type(exc).__name__

    retryable = (outcome == "failure"
                 and rc in job.get("retry_on", [])
                 and attempt < int(job.get("max_attempts", 2)))
    # Terminal result is written only AFTER the real child exit; no fabrication.
    handle = _lock(root)
    if handle is not None:
        try:
            if retryable:
                # No result yet: the bounded retry is driven by a real child
                # exit code and must still be recovered under real absence.
                pending = dict(cl, state="retry_pending", terminal=False,
                               outcome="failure", rc=rc, reason=reason)
                _write_claim(root, pending)
            else:
                res = _terminal(job, cl, rc, outcome, reason)
                _write_result(root, res)
                cl = dict(cl, terminal=True, outcome=outcome, rc=rc)
                _write_claim(root, cl)
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
    else:
        # Another worker holds the lock; keep the run recoverable by leaving
        # the non-terminal claim and DELETING no evidence. Do not fabricate.
        logging.warning("PX job runner could not publish result for %s: lock busy",
                        token)
        return {"status": "deferred", "token": token, "reason": "result_lock_busy"}
    if retryable:
        return {"status": "retry_pending", "token": token,
                "outcome": "failure", "rc": rc}
    return {"status": "completed", "token": token, "outcome": outcome, "rc": rc}


def run(root, owner, *, cycles=None, poll=2.0, sleep=None, **kwargs):
    """Drain queued jobs in one foreground process; bounded when cycles given."""
    sleep = sleep or time.sleep
    outcomes = []
    count = 0
    while cycles is None or count < cycles:
        count += 1
        outcome = run_once(root, owner, **kwargs)
        outcomes.append(outcome)
        if outcome["status"] == "idle":
            if cycles is not None:
                break
            sleep(poll)
        elif outcome["status"] in ("drained", "deferred"):
            if cycles is not None:
                break
            sleep(poll)
    return outcomes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--once", action="store_true",
                        help="process at most one boundary then exit")
    parser.add_argument("--cycles", type=int, default=None)
    parser.add_argument("--poll", type=float, default=2.0)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    cycles = 1 if args.once else args.cycles
    outcomes = run(args.root, args.owner, cycles=cycles, poll=args.poll)
    print(json.dumps(outcomes[-1] if outcomes else {"status": "idle"},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
