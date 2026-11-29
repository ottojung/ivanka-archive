#!/usr/bin/env python3
"""Sealed posthoc read-supported truth-31mer diagnostic; truth opened only now."""
import gzip,json,pathlib,statistics
BASE=pathlib.Path('/tmp/opencode/HxQt-pcr-cunning-20261129')
DATA=pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117')
COMP=str.maketrans('ACGTacgt','TGCAtgca')
def rc(s): return s.translate(COMP)[::-1]
def kmers(s):
    s=s.upper()
    return {min(s[i:i+31],rc(s[i:i+31])) for i in range(len(s)-30) if set(s[i:i+31])<=set('ACGT')}
def fasta(p):
    return [''.join(l.strip() for l in b.splitlines() if not l.startswith('>')) for b in p.read_text().split('>')[1:]]
rows=[]
for case in [c for c in json.loads((BASE/'ab-report.json').read_text())['cases'] if c.startswith('pcr_jackpot')]:
    p=DATA/case
    truth=fasta(p/'hidden-truth/haplotypes.fasta')[0]
    reads=[]
    for n in ('R1.fastq.gz','R2.fastq.gz'):
        with gzip.open(p/'reads'/n,'rt') as fh:
            reads.extend(l.strip().upper() for i,l in enumerate(fh) if i%4==1)
    observed=set().union(*(kmers(r) for r in reads))
    tk=kmers(truth)&observed
    d={'case':case,'truth31_in_reads':len(tk)}
    for arm in ('B','M','C'):
        seqs=fasta(BASE/'ab-runs'/f'{case}.{arm}.fa')
        got=set().union(*(kmers(s) for s in seqs))&tk
        d[arm]=len(got); d[arm+'_fraction']=round(len(got)/len(tk),4)
    rows.append(d)
out={'schema':'ivanka-x0k-cap24-native-posthoc-v1','not_qualification':True,
 'note':'Truth opened only after all 30 native outputs were fixed; diagnostic only.',
 'means':{a:round(statistics.mean(r[a+'_fraction'] for r in rows),4) for a in 'BMC'},
 'improved_C_vs_M':sum(r['C']>r['M'] for r in rows),'regressed_C_vs_M':sum(r['C']<r['M'] for r in rows),
 'improved_C_vs_B':sum(r['C']>r['B'] for r in rows),'regressed_C_vs_B':sum(r['C']<r['B'] for r in rows),
 'cases':rows}
(BASE/'ab-posthoc.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k!='cases'},indent=2))
for r in rows: print(r['case'],r['B_fraction'],r['M_fraction'],r['C_fraction'])
