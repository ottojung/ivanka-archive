"""Reclaim reproducible MiCall scratch only after full checkpoint verification."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time

from .micall_checkpoint import existing_case
from benchmarks.retained_artifacts import (
    native_artifacts, seal_terminal_evidence, terminal_retire, content_sha256,
)


def exact_absence(cid):
    """Only Podman's exact-ID absence status is authoritative."""
    if not isinstance(cid, str) or not re.fullmatch(r"[0-9a-f]{64}", cid):
        return False
    try:
        probe = subprocess.run(["podman", "container", "exists", cid],
                               capture_output=True, timeout=15, check=False)
        return probe.returncode == 1
    except (OSError, subprocess.TimeoutExpired):
        return False


def prune_case(root, row, images, truth, *, dead=exact_absence):
    """Validate committed results and exact detached-container absence."""
    identifier = row["id"]
    if not re.fullmatch(r"[a-z0-9_-]+", identifier):
        raise ValueError("invalid benchmark case identifier")
    if row["truth_validation"] != truth:
        raise ValueError("case truth provenance differs from pinned cohort")
    fields = {key: row[key] for key in
              ("id", "cohort", "family", "truth_validation", "input_sha256")}
    folder = Path(root) / identifier
    if existing_case(folder, fields, images) != row:
        raise ValueError("mismatched committed case checkpoint")
    cleaned = 0
    for name, result in row["results"].items():
        arm = folder / name
        scratch = arm / "scratch"
        if not scratch.exists():
            continue
        if not scratch.is_dir() or scratch.is_symlink():
            raise ValueError("scratch is not a real directory")
        cid = result.get("terminal_container_id")
        if (result.get("podman_stage") != "complete"
                or not isinstance(cid, str) or not re.fullmatch(r"[0-9a-f]{64}", cid)
                or not dead(cid)):
            continue  # Historical or unproved teardown is not deletion authority.
        if result["status"] == "success":
            final = result["final_dominant"]
            if final["source_output"] != "conseq.csv":
                continue  # Never remove a path named in an immutable legacy receipt.
            evidence = {"metrics": {"outputs": {"conseq.csv": {
                "sha256": final["conseq_csv_sha256"]}}}}
        elif result["status"] == "failed":
            evidence = {"failure": {"error": result.get("error"),
                                    "exit_code": result.get("exit_code")}}
        else:
            continue
        source = {"execution": content_sha256(arm / "execution.json"),
                  "matrix": content_sha256(folder / "matrix.json"), "cid": cid}
        evidence.update(candidate=result, native_outputs=native_artifacts(arm))
        seal = arm / "terminal_evidence.json"
        if not seal.exists() and not seal.is_symlink():
            seal_terminal_evidence(arm, evidence, source)
        retired = terminal_retire(arm, evidence_path=seal, source_hashes=source,
                                  container_dead=lambda cid=cid: dead(cid))
        cleaned += int(retired["retired"])
    return cleaned


def prune_completed(root):
    """Keep final CSVs, stderr, timing and immutable evidence for every arm."""
    root = Path(root)
    manifest = json.loads((root / "run_manifest.json").read_text())
    records = (root / "results.jsonl").read_text().splitlines(keepends=True)
    seen = set()
    deleted = 0
    for line in records:
        if not line.endswith("\n"):
            break  # Concurrent append is not a committed record.
        row = json.loads(line)
        if row["id"] in seen:
            raise ValueError("duplicate benchmark case identifier")
        seen.add(row["id"])
        deleted += prune_case(root, row, manifest["images"],
                              manifest["source_truth"])
    return len(seen), deleted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--watch-pid", type=int)
    args = parser.parse_args()
    while True:
        cases, cleaned = prune_completed(args.root)
        print(f"CHECKPOINTED={cases} SCRATCH_DIRS_RECLAIMED={cleaned}", flush=True)
        if not args.follow or (args.root / "attempt_completion.json").exists():
            break
        if args.watch_pid and not Path(f"/proc/{args.watch_pid}").exists():
            break
        time.sleep(30)


if __name__ == "__main__":
    main()
