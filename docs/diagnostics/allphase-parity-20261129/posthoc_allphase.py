#!/usr/bin/env python3
"""Sealed posthoc truth31 diagnostic and read-support audit."""
import gzip,json,pathlib,statistics
BASE=pathlib.Path('/tmp/opencode/HxQt-pcr-defaultpath-20261129'); DATA=pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117')
COMP=str.maketrans('ACGTacgt','TGCAtgca')
def rc(s): return s.translate(COMP)[::-1]
def km(s):
    s=s.upper(); return {min(s[i:i+31],rc(s[i:i+31])) for i in range(len(s)-30) if set(s[i:i+31])<=set('ACGT')}
def fasta(p): return [''.join(l.strip() for l in b.splitlines() if not l.startswith('>')) for b in p.read_text().split('>')[1:]]
doc=json.loads((BASE/'allphase-ab-report.json').read_text()); rows=[]
for case in doc['cases']:
    if case=='trace_below_guard': continue
    p=DATA/case; reads=[]
    for n in ('R1.fastq.gz','R2.fastq.gz'):
        with gzip.open(p/'reads'/n,'rt') as f: reads.extend(l.strip().upper() for i,l in enumerate(f) if i%4==1)
    obs=set().union(*(km(r) for r in reads))
    rec={'case':case}
    if case.startswith('pcr_jackpot'):
        truth=fasta(p/'hidden-truth/haplotypes.fasta')[0]; tk=km(truth)&obs; rec['truth31_in_reads']=len(tk)
    else: tk=set()
    for arm in 'BDA':
        seqs=fasta(BASE/'allphase-runs'/f'{case}.{arm}.fa')
        rec[arm+'_contigs']=len(seqs)
        rec[arm+'_unsupported_kmers']=sum(len(km(s)-obs) for s in seqs)
        if tk: rec[arm+'_truth31']=len(set().union(*(km(s) for s in seqs))&tk)
    rows.append(rec)
pcr=[r for r in rows if r['case'].startswith('pcr_jackpot')]
for r in pcr:
    for a in 'BDA': r[a+'_fraction']=round(r[a+'_truth31']/r['truth31_in_reads'],4)
out={'schema':'ivanka-x0k-allphase-posthoc-v1','not_qualification':True,
'note':'Truth opened only after all 30 outputs fixed; diagnostic only.',
'means':{a:round(statistics.mean(r[a+'_fraction'] for r in pcr),4) for a in 'BDA'},
'improved_A_vs_D':sum(r['A_truth31']>r['D_truth31'] for r in pcr),
'regressed_A_vs_D':sum(r['A_truth31']<r['D_truth31'] for r in pcr),
'improved_A_vs_B':sum(r['A_truth31']>r['B_truth31'] for r in pcr),
'regressed_A_vs_B':sum(r['A_truth31']<r['B_truth31'] for r in pcr),
'all_A_contig_kmers_read_supported':all(r['A_unsupported_kmers']==0 for r in rows),
'cases':rows}
(BASE/'allphase-posthoc.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k!='cases'},indent=2))
for r in pcr: print(r['case'],'contigs',r['B_contigs'],r['D_contigs'],r['A_contigs'],'truth31',r['B_fraction'],r['D_fraction'],r['A_fraction'])
