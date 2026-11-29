#!/usr/bin/env python3
"""Seeded variant: supply a contig derived only from the bias_only library reads.

Seed provenance is the library's own reads (no truth/reference). This exercises
the exact gate used by the candidate: retention runs when --seeds is supplied.
"""
import hashlib
import json
import os
import pathlib
import subprocess
import time

BASE = pathlib.Path("/tmp/opencode/HxQt-pcr-cunning-20261129")
OUT = BASE / "controls"
RUNS = BASE / "seeded-control-runs"
RUNS.mkdir(exist_ok=True)
BINS = {
    "base": pathlib.Path("/workspace/ivanka-combined-candidate-20261126/binaries/combined-950fe331"),
    "candidate": pathlib.Path("/workspace/ivanka-pcr-integration-950fe331-20261126/binaries/new-candidate"),
}
ENV = {"PATH": "/usr/bin:/bin"}

# The longest contig emitted by the base arm on the bias-only library is an
# observed-read-derived contig; use it as the caller-supplied seed.
raw = (BASE / "control-runs/bias_only.base.fa").read_bytes().splitlines()
contigs = []
for i, line in enumerate(raw):
    if line.startswith(b">"):
        contigs.append(b"".join(raw[i + 1:i + 2]))
seed_seq = max(contigs, key=len).decode()
seed = OUT / "read-derived-seed.fasta"
seed.write_text(f">library-derived-seed\n{seed_seq}\n")

results = []
for lib in ("independent", "trace_below_guard", "bias_only"):
    for name, binary in BINS.items():
        out = RUNS / f"{lib}.{name}.fa"
        err = RUNS / f"{lib}.{name}.err"
        with out.open("wb") as so, err.open("wb") as se:
            p = subprocess.Popen(
                [str(binary), "--reads1", str(OUT / f"{lib}.R1.fastq.gz"),
                 "--reads2", str(OUT / f"{lib}.R2.fastq.gz"),
                 "--seeds", str(seed),
                 "--output", str(out)], env=ENV, stdout=so, stderr=se)
            try:
                _, status, usage = os.wait4(p.pid, 0)
                code = os.waitstatus_to_exitcode(status)
            except ChildProcessError:
                code, usage = p.wait(), None
        data = out.read_bytes()
        stderr = err.read_bytes()
        results.append({
            "library": lib, "arm": name,
            "read_derived_seed_sha256": hashlib.sha256(seed.read_bytes()).hexdigest(),
            "seed_length": len(seed_seq),
            "exit_status": code,
            "contigs": sum(1 for l in data.splitlines() if l.startswith(b">")),
            "fasta_bytes": len(data),
            "fasta_sha256": hashlib.sha256(data).hexdigest(),
            "native_total_line": next((l.decode() for l in stderr.splitlines()
                                       if l.startswith(b"IVANKA_NATIVE_FRAGMENT_TOTAL")), None),
            "supplied_seed_protected_line": next((l.decode() for l in stderr.splitlines()
                                                  if b"supplied seeds protected" in l), None),
        })
report = {"schema": "ivanka-x0k-seeded-adversarial-v1", "not_qualification": True,
          "seed_provenance": "longest observed-read contig from bias_only base arm",
          "truth_or_reference_to_assembler": False, "results": results}
(BASE / "seeded-control-report.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
