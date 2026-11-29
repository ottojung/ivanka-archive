#!/usr/bin/env python3
"""Re-derive the two aggregate claims behind the PCR-jackpot diagnosis.

Reads only preserved result/receipt JSON. No assembler, truth, reference or
live-benchmark invocation. Prints the values quoted in README.md.
"""
import hashlib
import json
import pathlib

FROZEN = pathlib.Path("/workspace/ivanka-p1-full464-12d8c72-20261124/results.jsonl")
CAP = pathlib.Path("/workspace/ivanka-cap-sensitivity-7a445488-20261126")
BINS = {
    "base": pathlib.Path("/workspace/ivanka-combined-candidate-20261126/binaries/combined-950fe331"),
    "candidate": pathlib.Path("/workspace/ivanka-pcr-integration-950fe331-20261126/binaries/new-candidate"),
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def floor_check():
    assert sha(FROZEN) == "903ff012e4e35b0bc7b83c147c56f8ff3c5adc017d188a4679438c7e16eea10d"
    misses = []
    total = 0
    for line in FROZEN.read_text().splitlines():
        r = json.loads(line)
        if r["family"] != "pcr_jackpot":
            continue
        total += 1
        res = r["results"]
        iv = res["ivanka"]["score"]
        best = max(v["score"] for k, v in res.items()
                   if k != "ivanka" and isinstance(v.get("score"), (int, float)))
        if iv < 0.90 * best:
            misses.append(r["id"])
    return total, misses


def cap_check():
    report = json.loads((CAP / "cap_report.json").read_text())
    post = json.loads((CAP / "posthoc_cap.json").read_text())
    assert report["binary_sha256"] == sha(BINS["candidate"])
    rec = {(r["case"], r["cap"]): r for r in report["records"]}
    ph = {(r["case"], r["cap"]): r for r in post["cases"]}
    pcr = [c for c in report["predeclared_cases"] if c.startswith("pcr_jackpot")]
    ctrl = [c for c in report["predeclared_cases"] if not c.startswith("pcr_jackpot")]
    f = {cap: {c: ph[(c, cap)]["truth31_fraction"] for c in pcr} for cap in (16, 24, 32)}
    return {
        "all_exit_zero": all(r["exit_status"] == 0 for r in report["records"]),
        "means": {cap: round(sum(f[cap].values()) / len(pcr), 4) for cap in f},
        "improved_24": sum(f[24][c] > f[16][c] for c in pcr),
        "regressed_24": sum(f[24][c] < f[16][c] for c in pcr),
        "min_cap24": min(f[24].values()),
        "below_090_cap24": [c for c in pcr if f[24][c] < 0.90],
        "cap24_equals_cap32": all(f[24][c] == f[32][c] for c in pcr),
        "controls_byte_identical": all(
            len({rec[(c, cap)]["fasta_sha256"] for cap in (16, 24, 32)}) == 1
            for c in ctrl),
        "all_contig_kmers_read_supported": all(
            ph[(c, cap)]["contig_kmer_read_support_fraction"] == 1.0
            for c in report["predeclared_cases"] for cap in (16, 24, 32)),
    }


if __name__ == "__main__":
    total, misses = floor_check()
    print(json.dumps({
        "frozen_results_sha256": sha(FROZEN),
        "pcr_cases": total,
        "relative_floor_misses": len(misses),
        "miss_ids": misses,
        "binary_sha256": {k: sha(v) for k, v in BINS.items()},
        "cap_sensitivity": cap_check(),
    }, indent=2))
