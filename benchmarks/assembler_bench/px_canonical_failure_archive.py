"""Lossless scratch archival of exact indexed terminal infrastructure failures.

No outcome, input, native assembly, scored file, log or receipt is changed.
Apply only under the same exact arm lock and shared worker barrier as PX;
require a fresh exact-CID absence and a source-pinned independent review.
This is maintenance only, not a retry authorization or free-space gate.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

from benchmarks import compressed_tables as codec
from benchmarks.retained_artifacts import seal_terminal_evidence
from fail_closed_guard import resource_pool
from fail_closed_guard.errors import GuardExceeded
from . import px_attempt_retention as prior
from . import px_cohort_scheduler as sched
from .px_retention import _arm_from_receipt, _observed_dead, arm_output_dir

SEAL = "canonical_infrastructure_scratch_archive.json"
SCHEMA = "ivanka.px.canonical-infrastructure-archive.v1"
REFUSALS = (OSError, ValueError, RuntimeError, KeyError, TypeError,
            codec.TableError, GuardExceeded)


def bind(root, name, reports, leases):
    if Path(name).name != name or not name.endswith(".json"):
        raise ValueError("explicit canonical receipt filename required")
    path = root / "receipts" / name
    receipt = prior._read(path)
    arm = _arm_from_receipt(receipt)
    if (path != sched.receipt_path(root, arm)
            or sched.verify_receipt(root, arm) != receipt
            or receipt.get("outcome") != "failure"
            or receipt.get("failure_reason") not in sched.INFRASTRUCTURE_FAILURE_REASONS):
        raise ValueError("not an indexed canonical infrastructure failure")
    output = arm_output_dir(root, arm)
    if output.resolve() != output or not output.is_dir():
        raise ValueError("unsafe canonical output directory")
    cid, binding = prior._bound_report(root, receipt, reports, leases)
    source = {"receipt": prior._sha(path), "launcher_container_id": cid,
              **binding}
    return receipt, output, cid, source


def review(path, name, receipt_sha):
    path = Path(path)
    doc = prior._read(path)
    if (doc.get("schema") != "ivanka.px.canonical-infrastructure-review.v1"
            or doc.get("approved") is not True
            or doc.get("module_sha256") != prior._sha(Path(__file__).resolve())
            or doc.get("retention_sha256") != prior._sha(Path(prior.__file__).resolve())
            or not isinstance(doc.get("reviewer"), str) or not doc["reviewer"].strip()
            or doc.get("receipts", {}).get(name) != receipt_sha):
        raise ValueError("missing exact source/receipt independent review")
    return prior._sha(path)


def run_one(root, name, *, apply=False, review_path=None, dead=_observed_dead):
    root = Path(root).resolve(strict=True)
    if Path(name).name != name or not name.endswith(".json"):
        raise ValueError("explicit canonical receipt filename required")
    key = "px:" + Path(name).stem
    locks = root / "state" / "parallel-arm-locks"
    if locks.resolve() != locks or not locks.is_dir():
        raise ValueError("unsafe arm lock directory")
    lock = locks / (hashlib.sha256(key.encode()).hexdigest() + ".lock")
    barrier = prior._regular(root / ".global-worker.lock")
    barrier_identity = barrier.stat()

    def maintenance_requested():
        return any(p.exists() or p.is_symlink() for p in
                   (root / "STOP", root / "P1_BOUNDARY_CLAIM"))
    with resource_pool.locked(lock, blocking=False):
        with resource_pool.locked(barrier, shared=True, blocking=False):
            if not os.path.samestat(barrier_identity, prior._regular(barrier).stat()):
                raise ValueError("worker barrier inode changed")
            claim = resource_pool._path(root, key)
            if claim.exists() or claim.is_symlink() or maintenance_requested():
                raise ValueError("active claim or foreground maintenance")
            receipt, output, cid, source = bind(
                root, name, prior._reports(root), prior._leases(root))
            files = prior._candidates(output)
            result = {"schema":SCHEMA,"receipt":name,"source":source,
                      "allocated_bytes":sum(n for _,_,n in files),
                      "reclaimed_bytes":0,"apply":apply}
            if not apply:
                return result
            if review_path is None:
                raise ValueError("apply requires independent review")
            result["review_sha256"] = review(review_path, name, source["receipt"])
            if not dead(root,cid):
                raise ValueError("exact CID absence not proven")
            seal = output / SEAL
            if not (seal.exists() or seal.is_symlink()):
                manifest = [{"path":str(p.relative_to(output)),"sha256":prior._sha(p),
                             "bytes":size,"allocated":allocated}
                            for p,size,allocated in files]
                seal_terminal_evidence(output, {"failure":receipt,"files":manifest,
                    "storage_mode":prior.ARCHIVE_MODE},source,name=SEAL)
            planned = prior._planned_entries(output,receipt,source,prior.ARCHIVE_MODE,
                                             seal_name=SEAL)
            states = prior._verify_all(output,planned,prior.ARCHIVE_MODE)
            for p,item in sorted(planned.items()):
                if maintenance_requested():
                    result["deferred"] = True
                    break
                if states[p] == "archived":
                    continue
                # Reverify the claim and exact canonical source before every
                # file mutation. The arm lock prevents a concurrent retry.
                if (claim.exists() or claim.is_symlink()
                        or prior._sha(root/"receipts"/name) != source["receipt"]
                        or not dead(root,cid)):
                    raise ValueError("terminal identity changed")
                result["reclaimed_bytes"] += prior._archive_one(p,item,root)
            prior._verify_all(output,planned,prior.ARCHIVE_MODE)
            result["seal_sha256"] = prior._sha(seal)
            return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--receipt", action="append", required=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--review", type=Path)
    args = p.parse_args()
    if len(set(args.receipt)) != len(args.receipt):
        p.error("duplicate receipt")
    for name in args.receipt:
        try:
            print(json.dumps(run_one(args.root,name,apply=args.apply,
                                     review_path=args.review),sort_keys=True),flush=True)
        except REFUSALS as exc:
            print(json.dumps({"schema":SCHEMA,"receipt":name,"refused":str(exc)},
                             sort_keys=True),flush=True)


if __name__ == "__main__":
    main()
