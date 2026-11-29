#!/usr/bin/env python3
"""Sealed posthoc truth31 diagnostic; truth opened only after outputs fixed."""
import gzip,json,pathlib,statistics
BASE=pathlib.Path('/tmp/opencode/HxQt-pcr-defaultpath-20261129'); DATA=pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117')
COMP=str.maketrans('ACGTacgt','TGCAtgca')
def rc(s): return s.translate(COMP)[::-1]
def km(s):
    s=s.upper(); return {min(s[i:i+31],rc(s[i:i+31])) for i in range(len(s)-30) if set(s[i:i+31])<=set('ACGT')}
def fasta(p): return [''.join(l.strip() for l in b.splitlines() if not l.startswith('>')) for b in p.read_text().split('>')[1:]]
rows=[]
for case in json.loads((BASE/'default-ab-report.json').read_text())['cases']:
    if case=='trace_below_guard' or not case.startswith('pcr_jackpot'): continue
    p=DATA/case; truth=fasta(p/'hidden-truth/haplotypes.fasta')[0]
    reads=[]
    for n in ('R1.fastq.gz','R2.fastq.gz'):
        with gzip.open(p/'reads'/n,'rt') as f: reads.extend(l.strip().upper() for i,l in enumerate(f) if i%4==1)
    obs=set().union(*(km(r) for r in reads)); tk=km(truth)&obs
    r={'case':case,'truth31_in_reads':len(tk)}
    for arm in 'BMD':
        got=set().union(*(km(s) for s in fasta(BASE/'ab-runs'/f'{case}.{arm}.fa')))&tk
        r[arm]=len(got); r[arm+'_fraction']=round(len(got)/len(tk),4)
    rows.append(r)
out={'schema':'ivanka-x0k-default-cli-posthoc-v1','not_qualification':True,
 'note':'Truth opened only after all 30 outputs fixed; diagnostic only.',
 'means':{a:round(statistics.mean(r[a+'_fraction'] for r in rows),4) for a in 'BMD'},
 'improved_D_vs_B':sum(r['D']>r['B'] for r in rows),'regressed_D_vs_B':sum(r['D']<r['B'] for r in rows),'cases':rows}
(BASE/'default-posthoc.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k!='cases'},indent=2))
for r in rows: print(r['case'],r['B_fraction'],r['M_fraction'],r['D_fraction'])
