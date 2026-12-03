"""Full synthetic roster admission and exact terminal evidence retention.

Reuse the bounded pilot's guard, source/image pins and explicit slot. A
complete roster is never inferred from a partial attempt.
"""
import json
from pathlib import Path
import re

from benchmarks.fail_closed_guard.binding import CID
from benchmarks.fail_closed_guard.teardown import valid_proof, _inspected
from benchmarks.retained_artifacts import (
    RetentionGateError, native_artifacts, seal_terminal_evidence, terminal_retire,
)
from .p1_full464_controller import sha256


def full_cases(manifest):
    """Return a declared complete synthetic roster, or None for old pilots."""
    if "synthetic_cohort" not in manifest:
        return None
    if ("physical_canary" in manifest or "physical_cohort" in manifest
            or manifest.get("residual_cases") or manifest.get("control_cases")):
        raise ValueError("full synthetic and pilot/physical designs cannot mix")
    ids = manifest["synthetic_cohort"]["case_ids"]
    if (not isinstance(ids, list) or len(ids) != 464
            or any(not isinstance(cid, str)
                   or not re.fullmatch(r"[a-z0-9_]+-s[0-9]{3}", cid) for cid in ids)
            or len(set(ids)) != 464):
        raise ValueError("synthetic cohort requires 464 distinct case IDs")
    return tuple(ids)


def verify_full_roster(manifest, path, expected_sha):
    """Bind every declared case to the already attested canonical cohort."""
    ids = full_cases(manifest)
    if ids is None:
        return
    if (manifest["synthetic_cohort"]["cohort_sha256"] != expected_sha
            or sha256(path) != expected_sha):
        raise ValueError("synthetic roster differs from pinned cohort")
    cohort = json.loads(Path(path).read_text())
    actual = [case["id"] for case in cohort["cases"]]
    if len(actual) != 464 or set(ids) != set(actual):
        raise ValueError("synthetic roster differs from canonical case IDs")


def terminal_cid(row):
    """Only a valid exact-CID absence proof permits full-cohort continuation."""
    guard = row.get("guard") or {}
    proof = guard.get("teardown") or {}
    cid = proof.get("cid", "")
    if (not isinstance(cid, str) or not CID.fullmatch(cid)
            or not valid_proof(proof, cid)):
        raise RetentionGateError("synthetic terminal guard not proven")
    return cid


def retain_terminal(folder, row, env, *, inspect=_inspected):
    """Keep the scored consensus or explicit failure; retire only scratch."""
    folder = Path(folder)
    if json.loads((folder / "case.json").read_text()) != row:
        raise RetentionGateError("synthetic terminal row differs")
    cid = terminal_cid(row)
    result = row["result"]
    guard = row["guard"]

    def dead():
        return inspect(env, cid) is False

    if not dead():
        raise RetentionGateError("synthetic candidate still exists")
    if result.get("status") == "success":
        if guard.get("status") != "completed" or result.get("container_dead") is not True:
            raise RetentionGateError("successful synthetic guard not completed")
        digest = result["final_dominant"]["conseq_csv_sha256"]
        outputs = {"conseq.csv": {"sha256": digest}}
        rescore = result.get("uncovered_alignment")
        if rescore is not None:
            final = rescore["uncovered"]
            outputs[final["source_output"]] = {"sha256": final["output_sha256"]}
        evidence = {"metrics": {"outputs": outputs}}
    elif result.get("status") == "failed":
        evidence = {"failure": {"error": result.get("error"),
                                "exit_code": result.get("exit_code")}}
    else:
        raise RetentionGateError("nonterminal synthetic result")
    evidence.update(candidate=result, guard=guard,
                    case_sha256=sha256(folder / "case.json"),
                    native_outputs=native_artifacts(folder))
    source = result["source_hashes"]
    receipt, _ = seal_terminal_evidence(folder, evidence, source)
    return terminal_retire(folder, evidence_path=receipt,
                           container_dead=dead, source_hashes=source)
