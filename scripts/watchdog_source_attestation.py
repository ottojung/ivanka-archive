"""Read-only watchdog process and source consistency diagnostic.

A matching on-disk tree is not proof of the Python bytes already imported
by a live process. An optional independently reviewed source contract binds
observations to expected commit, source path, store and module digests.
This diagnostic never changes admission, services or worker journals.
"""

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

MODULES = (
    "watchdog.py",
    "watchdog_cli.py",
    "watchdog_contract.py",
    "tree.py",
    "proc.py",
    "lease.py",
    "heartbeat.py",
    "errors.py",
    "startup.py",
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def process(proc, pid):
    p = proc / str(pid)
    fields = (p / "stat").read_text().rsplit(")", 1)[1].split()
    env = {}
    for item in (p / "environ").read_bytes().split(b"\0"):
        key, sep, value = item.partition(b"=")
        if sep and key in (b"WATCHDOG_CODE", b"PYTHONPATH"):
            env[key.decode()] = value.decode()
    cmdline = (p / "cmdline").read_bytes()
    return {
        "fingerprint": [int(fields[19]), os.stat(p / "ns/pid").st_ino],
        "state": fields[0],
        "cmdline": cmdline.split(b"\0"),
        "cmdline_sha": hashlib.sha256(cmdline).hexdigest(),
        "code": env.get("WATCHDOG_CODE"),
        "pythonpath": env.get("PYTHONPATH", "").split(os.pathsep),
    }


def git(source, *args):
    r = subprocess.run(
        ["git", "-C", str(source), *args],
        capture_output=True,
        check=True,
        text=True,
        timeout=5,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )
    return r.stdout.strip()


def audit(*, root, proc, runfiles, expected=None, clock=time.time):
    reasons = []
    out = {"expected_contract_supplied": expected is not None}
    try:
        beat = json.loads((root / ".watchdog-alive.json").read_text())
        if expected is not None and not isinstance(expected, dict):
            raise ValueError("expected contract must be an object")
        if (
            not isinstance(beat, dict)
            or beat.get("schema") != "ivanka.watchdog-alive.v1"
        ):
            raise ValueError("not an ALIVE heartbeat")
        pid = beat["pid"]
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise ValueError("invalid pid")
        age = clock() - beat["at_utc"]
        out.update(
            pid=pid,
            heartbeat_age=age if math.isfinite(age) else None,
            graphroot=beat.get("graphroot"),
        )
        if not math.isfinite(age) or not 0 <= age <= 15:
            reasons.append("heartbeat_not_fresh")
        first = process(proc, pid)
        if first["fingerprint"] != beat["fingerprint"]:
            reasons.append("heartbeat_process_identity_mismatch")
        if first["cmdline_sha"] != beat.get("cmdline_sha"):
            reasons.append("heartbeat_command_identity_mismatch")
        if first["state"] in ("Z", "X", "x"):
            reasons.append("exited_process")
        if b"fail_closed_guard.watchdog_cli" not in first["cmdline"]:
            reasons.append("unexpected_process_module")
        if not first["code"]:
            raise ValueError("WATCHDOG_CODE missing")
        raw_source = Path(first["code"])
        source = raw_source.resolve(strict=True)
        if raw_source != source:
            reasons.append("source_path_not_canonical")
        out["actual_source"] = str(source)
        expected_pythonpath = [str(source), str(source / "benchmarks")]
        if first["pythonpath"] != expected_pythonpath:
            reasons.append("pythonpath_mismatch")
        out["head"] = git(source, "rev-parse", "HEAD")
        out["tracked_clean"] = not bool(
            git(source, "status", "--porcelain", "--untracked-files=no")
        )
        out["checkout_clean"] = not bool(
            git(source, "status", "--porcelain", "--untracked-files=normal")
        )
        if not out["checkout_clean"] and out["tracked_clean"]:
            reasons.append("untracked_source_entries")
        if not out["tracked_clean"]:
            reasons.append("tracked_source_dirty")
        out["source_hashes"] = {
            n: sha(source / "benchmarks/fail_closed_guard" / n) for n in MODULES
        }
        if len(runfiles) < 2:
            raise ValueError("both persistent and live service run files are required")
        run_bytes = [p.read_bytes() for p in runfiles]
        out["run_hashes"] = [hashlib.sha256(raw).hexdigest() for raw in run_bytes]
        if len(set(out["run_hashes"])) != 1:
            reasons.append("runfile_mismatch")
        for raw in run_bytes:
            matches = re.findall(
                r"^\s*export\s+WATCHDOG_CODE=([^\s]+)\s*$", raw.decode(), re.MULTILINE
            )
            if matches != [str(source)]:
                reasons.append("configured_source_mismatch")
                break
        if expected is not None:
            for k in ("head", "actual_source", "graphroot", "source_hashes"):
                if out.get(k) != expected.get(k):
                    reasons.append("expected_" + k + "_mismatch")
        if [sha(p) for p in runfiles] != out["run_hashes"]:
            reasons.append("runfiles_changed_during_audit")
        if {
            n: sha(source / "benchmarks/fail_closed_guard" / n) for n in MODULES
        } != out["source_hashes"]:
            reasons.append("source_changed_during_audit")
        last = process(proc, pid)
        final_age = clock() - beat["at_utc"]
        if not math.isfinite(final_age) or not 0 <= final_age <= 15:
            reasons.append("heartbeat_expired_during_audit")
        if (
            last["fingerprint"] != first["fingerprint"]
            or last["state"] in ("Z", "X", "x")
            or last["code"] != first["code"]
            or last["pythonpath"] != first["pythonpath"]
            or last["cmdline"] != first["cmdline"]
        ):
            reasons.append("process_changed_during_audit")
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        subprocess.SubprocessError,
    ) as e:
        reasons.append("observation_unavailable:" + type(e).__name__)
    out.update(ok=not reasons, reasons=reasons)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--expected", type=Path)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--proc", type=Path, default=Path("/proc"))
    ap.add_argument("--runfile", action="append", type=Path)
    a = ap.parse_args()
    runfiles = a.runfile or [
        Path("/etc/services.d/ivanka-watchdog/run"),
        Path("/run/service/ivanka-watchdog/run"),
    ]
    result = audit(
        root=a.root,
        proc=a.proc,
        runfiles=runfiles,
        expected=json.loads(a.expected.read_text()) if a.expected else None,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
