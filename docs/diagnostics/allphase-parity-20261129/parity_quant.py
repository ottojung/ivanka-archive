#!/usr/bin/env python3
"""Read-only quantification of step_by(2) parity loss in read_backed scoring.

Models scoring::count exactly on read-derived contigs and reads. No truth,
reference, rival or evaluator file is opened. No assembler arm is run here.
"""
import gzip, json, pathlib

K = 31
BASE = pathlib.Path('/tmp/opencode/HxQt-pcr-defaultpath-20261129')
DATA = pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117/pcr_jackpot-s002')
COMP = str.maketrans('ACGTacgt', 'TGCAtgca')


def rc(s):
    return s.translate(COMP)[::-1]


def ck(s):
    return min(s, rc(s))


def fasta(path):
    return [''.join(l.strip() for l in b.splitlines() if not l.startswith('>'))
            for b in path.read_text().split('>')[1:]]


def load(p):
    with gzip.open(p, 'rt') as f:
        L = f.read().splitlines()
    return [(L[i][1:].split()[0], L[i + 1], L[i + 3]) for i in range(0, len(L), 4)]


r1 = load(DATA / 'reads/R1.fastq.gz')
r2 = load(DATA / 'reads/R2.fastq.gz')
contig = fasta(BASE / 'ab-runs/pcr_jackpot-s002.B.fa')[0]


def coverage(reads, step):
    hits = {}
    for i in range(len(contig) - K + 1):
        hits.setdefault(ck(contig[i:i + K]), []).append(i)
    depth = [0] * (len(contig) - K + 1)
    pairs = 0
    for a, b in reads:
        loci = set()
        for read in (a[1].upper(), b[1].upper()):
            if len(read) < K:
                continue
            for pos in range(0, len(read) - K + 1, step):
                loci.update(hits.get(ck(read[pos:pos + K]), ()))
        if len(loci) < 2:
            continue
        pairs += 1
        for i in loci:
            depth[i] += 1
    return {'contig_positions': len(depth), 'coverage': sum(v >= 3 for v in depth),
            'covered_fraction': round(sum(v >= 3 for v in depth) / len(depth), 4),
            'pairs_with_support': pairs}


original = list(zip(r1, r2))
res = {'target': 'read-derived dominant contig from prior default A/B (pcr_jackpot-s002.B.fa)',
       'contig_length': len(contig), 'original': {
           'step2': coverage(original, 2), 'step1': coverage(original, 1)}}

# Adversarial same-start libraries: exact substring offsets of R1 in the contig.
even, odd = [], []
for a, b in original:
    s = a[1].upper()
    start = contig.find(s)
    if start < 0:
        continue
    (even if start % 2 == 0 else odd).append((a, b))
res['exact_substring_pairs'] = len(even) + len(odd)
res['even_start_pairs'] = len(even)
res['odd_start_pairs'] = len(odd)
res['same_start_even'] = {'step2': coverage(even[:1000], 2), 'step1': coverage(even[:1000], 1)}
res['same_start_odd'] = {'step2': coverage(odd[:1000], 2), 'step1': coverage(odd[:1000], 1)}
out = BASE / 'parity-quant.json'
out.write_text(json.dumps(res, indent=2) + '\n')
print(json.dumps(res, indent=2))
