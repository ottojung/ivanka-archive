#!/usr/bin/env python3
"""Build read-only adversarial libraries for amplification-bias vs independent-evidence.

All selections are derived from the READS themselves (canonical-31mer connected
components). No truth, reference, subtype or evaluator file is read. Output FASTQs
are written only into this agent's isolated evidence directory.
"""
import gzip
import hashlib
import json
import pathlib

K = 31
SRC = pathlib.Path("/workspace/ivanka-synthetic-abundance15-464-20261117/pcr_jackpot-s002/reads")
OUT = pathlib.Path("/tmp/opencode/HxQt-pcr-cunning-20261129/controls")
OUT.mkdir(parents=True, exist_ok=True)

COMP = str.maketrans("ACGT", "TGCA")


def rc(s):
    return s.translate(COMP)[::-1]


def kmers(seq):
    return {min(seq[i:i + K], rc(seq[i:i + K])) for i in range(len(seq) - K + 1)}


def load(path):
    with gzip.open(path, "rt") as fh:
        lines = fh.read().splitlines()
    return [(lines[i][1:].split()[0], lines[i + 1], lines[i + 3])
            for i in range(0, len(lines), 4)]


r1 = load(SRC / "R1.fastq.gz")
r2 = load(SRC / "R2.fastq.gz")
assert len(r1) == len(r2) == 10000
pairs = [(r1[i], r2[i]) for i in range(len(r1))]

# Canonical-31mer connected components over distinct R1 sequences.
kseq = {}
for _, (_, s, _) in enumerate(r1):
    kseq.setdefault(s, kmers(s))
seqs = list(kseq)
parent = {s: s for s in seqs}


def find(x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def union(a, b):
    ra, rb = find(a), find(b)
    if ra != rb:
        parent[rb] = ra


owner = {}
for s in seqs:
    for k in kseq[s]:
        if k in owner:
            union(s, owner[k])
        else:
            owner[k] = s

comp = {}
for s in seqs:
    comp.setdefault(find(s), set()).update(kseq[s])
comps = sorted(comp.values(), key=len, reverse=True)
sizes = [len(c) for c in comps]
print("distinct R1 sequences:", len(seqs), "components:", len(comps))
print("component kmer-set sizes (largest first):", sizes[:15])

# Map each pair to its component's kmer-set index by exact R1 sequence membership.
cindex = {}
for idx, c in enumerate(comps):
    for k in c:
        cindex[k] = idx
member = []
for pair in pairs:
    ks = kseq[pair[0][1]]
    votes = {cindex[k] for k in ks if k in cindex}
    member.append(votes.pop() if len(votes) == 1 else None)

a_idx, b_idx = 0, 1
A = [pairs[i] for i, m in enumerate(member) if m == a_idx]
B = [pairs[i] for i, m in enumerate(member) if m == b_idx]
print("region A pairs:", len(A), "region B pairs:", len(B))
assert A and B
# Guarantee the two selected regions share no canonical 31mer (read-derived only).
assert not (comps[a_idx] & comps[b_idx])


def distinct_pairs(rows):
    seen = set()
    for a, b in rows:
        ia = min(a[1], rc(a[1]))
        ib = min(b[1], rc(b[1]))
        seen.add(tuple(sorted((ia, ib))))
    return len(seen)


def write_fastq(name, rows):
    p1 = OUT / f"{name}.R1.fastq.gz"
    p2 = OUT / f"{name}.R2.fastq.gz"
    with gzip.open(p1, "wt") as f1, gzip.open(p2, "wt") as f2:
        for i, (a, b) in enumerate(rows):
            f1.write(f"@{name}:{i} 1:N:0:1\n{a[1]}\n+\n{a[2]}\n")
            f2.write(f"@{name}:{i} 2:N:0:1\n{b[1]}\n+\n{b[2]}\n")
    return p1, p2


# For the trace control, repeat ONE distinct read-pair identity so that the
# library-share guard (1% of distinct pairs), not raw copy count, is exercised.
def identity(row):
    a, b = row
    return tuple(sorted((min(a[1], rc(a[1])), min(b[1], rc(b[1])))))


by_id = {}
for row in B:
    by_id.setdefault(identity(row), []).append(row)
trace_pair = max(by_id.values(), key=len)[0]
trace_rows = [trace_pair] * 20

specs = [
    ("bias_only", A, []),
    ("independent", A[:len(A) - 80], B[:80]),
    ("trace_below_guard", A[:len(A) - 20], trace_rows),
]
manifest = {"source": str(SRC), "k": K, "components": len(comps),
            "region_A_pairs": len(A), "region_B_pairs": len(B),
            "region_A_kmers": len(comps[a_idx]), "region_B_kmers": len(comps[b_idx]),
            "shared_kmers": len(comps[a_idx] & comps[b_idx]), "libraries": {}}
for name, arows, brows in specs:
    rows = arows + brows
    p1, p2 = write_fastq(name, rows)
    manifest["libraries"][name] = {
        "A_pairs": len(arows), "B_pairs": len(brows),
        "distinct_pairs": distinct_pairs(rows),
        "B_distinct_pairs": distinct_pairs(brows),
        "B_share_of_distinct": round(distinct_pairs(brows) / distinct_pairs(rows), 6),
        "R1_sha256": hashlib.sha256(p1.read_bytes()).hexdigest(),
        "R2_sha256": hashlib.sha256(p2.read_bytes()).hexdigest(),
    }

empty = OUT / "empty-seeds.fasta"
empty.write_bytes(b"")
manifest["empty_seed_sha256"] = hashlib.sha256(empty.read_bytes()).hexdigest()
(OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
print(json.dumps(manifest, indent=2))
