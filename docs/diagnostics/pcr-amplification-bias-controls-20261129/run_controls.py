#!/usr/bin/env python3
"""Bounded standalone A/B of base vs candidate on read-only adversarial libraries.

No truth/reference/rival file is opened here. Region-B canonical 31mers are
derived from the reads themselves in build_controls.py and are used only in the
POSTHOC analysis of emitted FASTAs, never as assembler input.
"""
import gzip
import hashlib
import json
import os
import pathlib
import subprocess
import time

BASE = pathlib.Path("/tmp/opencode/HxQt-pcr-cunning-20261129")
OUT = BASE / "controls"
RUNS = BASE / "control-runs"
RUNS.mkdir(exist_ok=True)
BINS = {
    "base": pathlib.Path("/workspace/ivanka-combined-candidate-20261126/binaries/combined-950fe331"),
    "candidate": pathlib.Path("/workspace/ivanka-pcr-integration-950fe331-20261126/binaries/new-candidate"),
}
HEADS = {"base": "950fe331dfcd857011bfd63f9eeca92462708545", "candidate": "7a445488"}
ENV = {"PATH": "/usr/bin:/bin"}
COMP = str.maketrans("ACGT", "TGCA")


def rc(s):
    return s.translate(COMP)[::-1]


def kmers(seq, k=31):
    return {min(seq[i:i + k], rc(seq[i:i + k])) for i in range(len(seq) - k + 1)}


def load(path):
    with gzip.open(path, "rt") as fh:
        lines = fh.read().splitlines()
    return [(lines[i][1:].split()[0], lines[i + 1], lines[i + 3])
            for i in range(0, len(lines), 4)]


# Recompute region-B 31mers from the source reads (read-derived only).
src = pathlib.Path("/workspace/ivanka-synthetic-abundance15-464-20261117/pcr_jackpot-s002/reads")
recs = load(src / "R1.fastq.gz")
kseq = {}
for r in recs:
    kseq.setdefault(r[1], kmers(r[1]))
seqs = list(kseq)
parent = {s: s for s in seqs}


def find(x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


owner = {}
for s in seqs:
    for k in kseq[s]:
        if k in owner:
            a, b = find(s), find(owner[k])
            if a != b:
                parent[b] = a
        else:
            owner[k] = s
comp = {}
for s in seqs:
    comp.setdefault(find(s), set()).update(kseq[s])
comps = sorted(comp.values(), key=len, reverse=True)
B_KMERS = comps[1]  # same component index used by build_controls.py

results = []
for lib in ("bias_only", "independent", "trace_below_guard"):
    for name, binary in BINS.items():
        out = RUNS / f"{lib}.{name}.fa"
        err = RUNS / f"{lib}.{name}.err"
        start = time.monotonic()
        with out.open("wb") as so, err.open("wb") as se:
            p = subprocess.Popen(
                [str(binary), "--reads1", str(OUT / f"{lib}.R1.fastq.gz"),
                 "--reads2", str(OUT / f"{lib}.R2.fastq.gz"),
                 "--seeds", str(OUT / "empty-seeds.fasta"),
                 "--output", str(out)],
                env=ENV, stdout=so, stderr=se)
            try:
                _, status, usage = os.wait4(p.pid, 0)
                code = os.waitstatus_to_exitcode(status)
            except ChildProcessError:
                code, usage = p.wait(), None
        elapsed = round(time.monotonic() - start, 3)
        raw = out.read_bytes()
        stderr = err.read_bytes()
        seqs_out = [b"".join(l.strip() for l in raw.splitlines()[i + 1:i + 2])
                    for i, l in enumerate(raw.splitlines()) if l.startswith(b">")]
        b_hits = sum(1 for s in seqs_out if kmers(s.decode()) & B_KMERS)
        results.append({
            "library": lib, "arm": name, "source_head": HEADS[name],
            "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "exit_status": code, "seconds": elapsed,
            "peak_rss_kb": usage.ru_maxrss if usage else None,
            "contigs": len(seqs_out), "fasta_bytes": len(raw),
            "fasta_sha256": hashlib.sha256(raw).hexdigest() if code == 0 else None,
            "contigs_with_region_B_31mers": b_hits,
            "native_fragment_provenance_lines": stderr.count(b"IVANKA_NATIVE_FRAGMENT_RETAINED"),
        })

report = {
    "schema": "ivanka-x0k-amplification-bias-vs-independent-evidence-v1",
    "not_qualification": True,
    "truth_or_reference_to_assembler": False,
    "region_B_31mer_source": "read-derived canonical-31mer connected component index 1",
    "results": results,
}
(BASE / "control-report.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
