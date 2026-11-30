#!/usr/bin/env python3
"""First-principles re-derivation of frozen-original signed-power PSI evidence.

The controller (final_original_psi_198.py) and the merged partial audit tool
(independent_frozen_psi_audit.py) both call psi_acceptance.summarize for the
signed-power mathematics.  This tool deliberately reimplements Psi(r), its
moments and its tail-dominance certificate from the definition, using only the
standard library, so a shared implementation error cannot self-certify.

It reads case metrics from an audited root read-only, never writes inside that
root, and emits counts and public pinned digests only: no sample identifier,
score-to-truth input, assembler invocation or qualification claim.
"""

import argparse
import hashlib
import json
import math
from collections import Counter
from decimal import Decimal, localcontext
from pathlib import Path

SCHEMA = "ivanka.p0.independent-signed-power-rederivation.v1"
RIVALS = ("iva", "haploflow", "megahit", "abyss", "spades", "velvet")
EXPECTED = 198
IMAGE = "73f29f0233da2ecd1ab126178cba4deb9e246bff5a6f770ab021a8f36d71081b"
MANIFEST = "9db6e1b569b17aed8b7e96abea495b09374e609478834371e2943b16df36884f"
PANEL = "018f6ab2e28a6abbbc2ba9dbaa522a42c8c45531276530a8956489f8e21cc4a8"
SIGNED_POWER_KEYS = ("psi0", "psi1", "psi2")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_finished_rows(root, image=IMAGE, panel=PANEL):
    """Read core-attested finished case metrics; return rows and failure counts.

    This is a compact, independent re-check of the case-key, image, panel,
    receipt identity and finite-metric obligations.  It is not a replacement
    for the frozen-checkpoint SHA chain verified by the merged audit tool.
    """
    reasons = Counter()
    rows = []
    cases = root / "physical-cases"
    for folder in sorted(cases.iterdir()):
        if not folder.is_dir():
            continue
        score_path = folder / "posthoc_score.json"
        receipt_path = folder / "prospective-execution.json"
        if not (score_path.is_file() and receipt_path.is_file()):
            continue
        reasons["finished_with_both_files"] += 1
        score = json.loads(score_path.read_text())
        receipt = json.loads(receipt_path.read_text())
        checks = {
            "case_key_mismatch": score.get("case_sha256") == folder.name,
            "receipt_key_mismatch": receipt.get("sample_sha256") == folder.name,
            "image_drift": score.get("candidate_image_sha256") == image,
            "panel_drift": score.get("reference_panel_sha256") == panel,
            "receipt_image_drift": receipt.get("candidate_image_id") == image,
            "status_not_success": receipt.get("status") == "success",
            "nonfinite_metric": (
                math.isfinite(score.get("candidate_score", math.nan))
                and math.isfinite(score.get("candidate_runtime_seconds", math.nan))
            ),
        }
        failed = [name for name, ok in checks.items() if not ok]
        if failed:
            for name in failed:
                reasons[name] += 1
            continue
        rows.append(score)
    return rows, dict(reasons)


def signed_power(values):
    """Return Psi moments and tail certificate for signed deltas (positive wins).

    Psi(r) = (1/n) sum_i sign(d_i) |d_i|^r, including r=0 and zero deltas in n.
    The tail-dominance certificate is the exact Abel-summation condition that
    every cumulative net count, taken from the largest magnitude downwards, is
    nonnegative.  Together with a strictly positive Psi(0) that certifies
    Psi(r)>0 for every real r>=0 without a root search.
    """
    with localcontext() as ctx:
        ctx.prec = 80
        data = [Decimal(str(value)) for value in values]
        if not data:
            return {"paired": 0, "psi0": None, "psi1": None, "psi2": None,
                    "gains": 0, "losses": 0, "ties": 0,
                    "positive_all_nonnegative": False,
                    "psi_at_positive_infinity": "0"}
        n = Decimal(len(data))
        gains = sum(value > 0 for value in data)
        losses = sum(value < 0 for value in data)
        moments = {
            "psi0": (Decimal(gains) - Decimal(losses)) / n,
            "psi1": sum((value for value in data if value), Decimal(0)) / n,
            "psi2": sum((value * value if value > 0 else -value * value
                         for value in data if value), Decimal(0)) / n,
        }
        net_at_magnitude = Counter()
        for value in data:
            if value:
                net_at_magnitude[abs(value)] += 1 if value > 0 else -1
        terms = sorted((magnitude, net)
                       for magnitude, net in net_at_magnitude.items() if net)
        cumulative = Decimal(0)
        certificate = True
        min_cumulative = None
        for _, net in reversed(terms):
            cumulative += net
            if min_cumulative is None or cumulative < min_cumulative:
                min_cumulative = cumulative
            if cumulative < 0:
                certificate = False
        if not terms:
            infinity = "0"
        elif terms[-1][0] > 1:
            infinity = "+inf" if terms[-1][1] > 0 else "-inf"
        elif terms[-1][0] < 1:
            infinity = "0"
        else:
            infinity = str(terms[-1][1] / n)
        return {
            "paired": len(data),
            "psi0": float(moments["psi0"]),
            "psi1": float(moments["psi1"]),
            "psi2": float(moments["psi2"]),
            "gains": gains, "losses": losses, "ties": len(data) - gains - losses,
            "positive_all_nonnegative": bool(certificate and moments["psi0"] > 0),
            "psi_at_positive_infinity": infinity,
            "tail_certificate_holds": certificate,
            "min_cumulative_net": int(min_cumulative) if min_cumulative is not None else None,
            "top_net_count": int(terms[-1][1]) if terms else None,
        }


def rival_completeness(rows, expected=EXPECTED):
    """Paired plus unpaired must equal attested; only full pairing is eligible."""
    result = {}
    for tool in RIVALS:
        paired = sum(row["original_rivals"][tool].get("status") == "success"
                     for row in rows)
        unpaired = len(rows) - paired
        result[tool] = {
            "paired": paired,
            "unpaired_among_finished": unpaired,
            "missing_or_failed_total": expected - paired,
            "unfinished_cases": expected - len(rows),
            "full_cohort_eligible": len(rows) == expected and paired == expected,
            "identity_holds": paired + unpaired == len(rows),
        }
    return result


def recomputed_floor_failures(rows):
    """Recompute the >=90% per-sample floors from the retained metrics."""
    failures = {"best_available": 0, "iva": 0}
    cache_mismatch = 0
    for row in rows:
        rivals = row.get("original_rivals", {})
        peers = [r["score"] for tool, r in rivals.items()
                 if tool in RIVALS and r.get("status") == "success"]
        iva = rivals.get("iva", {})
        if not peers or iva.get("status") != "success":
            continue
        best = max(peers)
        value = row["candidate_score"]
        failures["best_available"] += value < 0.90 * best
        failures["iva"] += value < 0.90 * iva["score"]
        cache_mismatch += (
            row.get("original_best_available_rival_score") != best
            or row.get("original_iva_score") != iva["score"]
        )
    failures["reported_cache_mismatch"] = cache_mismatch
    return failures


def paired_deltas(rows, tool, axis):
    """Score delta is candidate minus rival; runtime delta is rival minus candidate."""
    matched = [(row, row["original_rivals"][tool]) for row in rows
               if row["original_rivals"][tool].get("status") == "success"]
    if axis == "score":
        return [row["candidate_score"] - rival["score"] for row, rival in matched]
    return [rival["runtime_seconds"] - row["candidate_runtime_seconds"]
            for row, rival in matched]


def _proof(reference, tool, axis):
    """Normalize a controller report or an audit report to a proof dict."""
    axis_entry = reference["comparators"][tool].get(axis) or {}
    proof = dict(axis_entry.get("proof") or {})
    if proof.get("paired") is None:
        proof["paired"] = axis_entry.get("paired")
    return proof


def cross_check(mine, reference):
    """Compare this re-derivation against a report without sharing its math."""
    mismatches = []
    for tool in RIVALS:
        for axis in ("score", "runtime"):
            proof = _proof(reference, tool, axis)
            own = mine["comparators"][tool][axis]
            for key in SIGNED_POWER_KEYS:
                if key in proof and own[key] != proof[key]:
                    mismatches.append(f"{tool}/{axis}/{key}")
            for our_key, their_key in (("gains", "gains"), ("losses", "losses"),
                                       ("ties", "ties"), ("paired", "paired")):
                if their_key in proof and own[our_key] != proof[their_key]:
                    mismatches.append(f"{tool}/{axis}/{our_key}")
            if ("psi_at_positive_infinity" in proof
                    and own["psi_at_positive_infinity"] != proof["psi_at_positive_infinity"]):
                mismatches.append(f"{tool}/{axis}/psi_at_positive_infinity")
            if ("positive_all_nonnegative" in proof
                    and own["positive_all_nonnegative"] != proof["positive_all_nonnegative"]):
                mismatches.append(f"{tool}/{axis}/positive_all_nonnegative")
    return mismatches


def diagnose(root, expected=EXPECTED, image=IMAGE, panel=PANEL, references=()):
    rows, attestation = read_finished_rows(root, image=image, panel=panel)
    completeness = rival_completeness(rows, expected)
    comparators = {}
    for tool in RIVALS:
        comparators[tool] = {
            axis: signed_power(paired_deltas(rows, tool, axis))
            for axis in ("score", "runtime")
        }
        comparators[tool].update(completeness[tool])
    quality = recomputed_floor_failures(rows)
    complete = len(rows) == expected
    full_cohort = complete and all(item["full_cohort_eligible"]
                                   for item in comparators.values())
    checks = {}
    for label, path in references:
        checks[label] = {
            "sha256": sha256(path),
            "mismatches": cross_check(
                {"comparators": comparators}, json.loads(Path(path).read_text())),
        }
    return {
        "schema": SCHEMA,
        "scope": "COMPLETE_COHORT_DIAGNOSTIC" if complete else "EXPLICITLY_PARTIAL",
        "expected_cases": expected,
        "attested_finished_cases": len(rows),
        "attestation_core": attestation,
        "comparators": comparators,
        "recomputed_quality_floor_failures": quality,
        "full_cohort_eligible": full_cohort,
        "status": ("COMPLETE_COHORT_DIAGNOSTIC_NOT_QUALIFICATION" if complete
                   else "PARTIAL_DIAGNOSTIC_COHORT_INCOMPLETE"),
        "qualification_claim": "NONE",
        "contains_sample_identifiers": False,
        "reference_cross_checks": checks,
    }


def self_test():
    """Boundary, tie, zero, minimum, missing-arm and tail-certificate checks."""
    empty = signed_power([])
    assert empty["paired"] == 0 and empty["psi0"] is None
    zero = signed_power([0, 0])
    assert zero["psi0"] == 0 and not zero["positive_all_nonnegative"]
    assert signed_power([1, -1])["psi0"] == 0
    assert signed_power([1, -1])["positive_all_nonnegative"] is False
    tie = signed_power([1, 0, 0])
    assert (tie["paired"], tie["gains"], tie["losses"], tie["ties"]) == (3, 1, 0, 2)
    assert tie["psi0"] == 1 / 3 and tie["psi1"] == 1 / 3 and tie["psi2"] == 1 / 3
    assert tie["positive_all_nonnegative"] is True
    analytic = signed_power([Decimal(3), Decimal(-1), Decimal(1)])
    assert analytic["psi0"] == 1 / 3
    assert analytic["psi1"] == 1 and analytic["psi2"] == 3
    tail_negative = signed_power([2, 2, -3])
    assert tail_negative["psi_at_positive_infinity"] == "-inf"
    assert tail_negative["positive_all_nonnegative"] is False
    interior = signed_power([10, -4, -4, -4])
    assert interior["min_cumulative_net"] == -2
    assert interior["tail_certificate_holds"] is False
    uniform = signed_power([1, 1, 1])
    assert uniform["min_cumulative_net"] == 3 and uniform["top_net_count"] == 3
    arms = rival_completeness([], expected=3)
    assert all(not item["full_cohort_eligible"] and item["identity_holds"]
               for item in arms.values())
    one = {"original_rivals": {tool: {"status": "success", "score": 1,
                                      "runtime_seconds": 1} for tool in RIVALS}}
    arms = rival_completeness([one, one, one], expected=3)
    assert all(item["paired"] == 3 and item["full_cohort_eligible"]
               for item in arms.values())
    arms = rival_completeness([one, one, one], expected=4)
    assert all(not item["full_cohort_eligible"] for item in arms.values())
    floor_rivals = {tool: {"status": "success", "score": 100,
                           "runtime_seconds": 1} for tool in RIVALS}
    floor_rivals["iva"] = {"status": "success", "score": 90, "runtime_seconds": 1}
    floor_row = {"candidate_score": 100,
                 "original_best_available_rival_score": 100,
                 "original_iva_score": 90, "original_rivals": floor_rivals}
    assert recomputed_floor_failures([floor_row]) == {
        "best_available": 0, "iva": 0, "reported_cache_mismatch": 0}
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="read-only audited case root")
    parser.add_argument("--expected", type=int, default=EXPECTED)
    parser.add_argument("--compare", action="append", default=[],
                        help="label=path of a report to cross-check; repeatable")
    parser.add_argument("--out", type=Path, help="output JSON outside the audited root")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        assert self_test()
        print("SELF_TEST_OK")
        return 0
    if args.root is None:
        parser.error("--root is required unless --self-test is used")
    references = []
    for item in args.compare:
        if "=" not in item:
            parser.error("--compare must be label=path")
        label, path = item.split("=", 1)
        references.append((label, Path(path)))
    result = diagnose(args.root, expected=args.expected, references=references)
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        resolved = args.out.resolve()
        if resolved.is_relative_to(args.root.resolve()):
            parser.error("--out must be outside the audited root")
        with args.out.open("x", encoding="utf-8") as handle:
            handle.write(text)
    else:
        print(text, end="")
    print("RE_DERIVATION", result["status"], "attested",
          result["attested_finished_cases"], "of", result["expected_cases"],
          "cross_check_mismatches",
          sum(len(item["mismatches"]) for item in result["reference_cross_checks"].values()),
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
