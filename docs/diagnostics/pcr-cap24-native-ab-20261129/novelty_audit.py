#!/usr/bin/env python3
"""Read-only audit: are cap24's extra native contigs distinct and read-supported?"""
import gzip,json,pathlib
BASE=pathlib.Path('/tmp/opencode/HxQt-pcr-cunning-20261129'); DATA=pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117')
COMP=str.maketrans('ACGTacgt','TGCAtgca')
def rc(s): return s.translate(COMP)[::-1]
def kmers(s):
    s=s.upper(); return {min(s[i:i+31],rc(s[i:i+31])) for i in range(len(s)-30) if set(s[i:i+31])<=set('ACGT')}
def fasta(p): return [''.join(l.strip() for l in b.splitlines() if not l.startswith('>')) for b in p.read_text().split('>')[1:]]
rows=[]
for case in [c for c in json.loads((BASE/'ab-report.json').read_text())['cases'] if c.startswith('pcr_jackpot')]:
    p=DATA/case; reads=[]
    for n in ('R1.fastq.gz','R2.fastq.gz'):
        with gzip.open(p/'reads'/n,'rt') as fh: reads.extend(l.strip().upper() for i,l in enumerate(fh) if i%4==1)
    observed=set().union(*(kmers(r) for r in reads))
    m=set().union(*(kmers(s) for s in fasta(BASE/'ab-runs'/f'{case}.M.fa')))
    cseq=fasta(BASE/'ab-runs'/f'{case}.C.fa'); extra=cseq[len(fasta(BASE/'ab-runs'/f'{case}.M.fa')):]
    novel=[s for s in extra if not (kmers(s)&m)]
    unsup=sum(1 for s in cseq if kmers(s)-observed)
    rows.append({'case':case,'M_contigs':len(fasta(BASE/'ab-runs'/f'{case}.M.fa')),'C_contigs':len(cseq),
      'C_extra':len(extra),'C_extra_novel_vs_M':len(novel),'C_contigs_with_unobserved_31mers':unsup,
      'all_C_kmers_read_supported':unsup==0})
out={'schema':'ivanka-x0k-cap24-novelty-v1','not_qualification':True,'cases':rows}
(BASE/'novelty-report.json').write_text(json.dumps(out,indent=2)+'\n')
for r in rows: print(r['case'],r['M_contigs'],'->',r['C_contigs'],'extra',r['C_extra'],'novel',r['C_extra_novel_vs_M'],'unsupported',r['C_contigs_with_unobserved_31mers'])
