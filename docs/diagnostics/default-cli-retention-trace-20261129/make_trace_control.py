#!/usr/bin/env python3
"""Read-derived trace control: no truth/reference, only original FASTQ strings."""
import gzip,hashlib,json,pathlib
K=31
SRC=pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117/pcr_jackpot-s002/reads')
OUT=pathlib.Path('/tmp/opencode/HxQt-pcr-defaultpath-20261129/controls'); OUT.mkdir(exist_ok=True)
COMP=str.maketrans('ACGTacgt','TGCAtgca')
def rc(s): return s.translate(COMP)[::-1]
def km(s):
    s=s.upper(); return {min(s[i:i+K],rc(s[i:i+K])) for i in range(len(s)-K+1) if set(s[i:i+K])<=set('ACGT')}
def load(p):
    with gzip.open(p,'rt') as f:
        L=f.read().splitlines()
    return [(L[i][1:].split()[0],L[i+1],L[i+3]) for i in range(0,len(L),4)]
r1=load(SRC/'R1.fastq.gz'); r2=load(SRC/'R2.fastq.gz')
assert len(r1)==len(r2)==10000
ks={}
for r in r1: ks.setdefault(r[1],km(r[1]))
seqs=list(ks); par={s:s for s in seqs}
def find(x):
    while par[x]!=x: par[x]=par[par[x]]; x=par[x]
    return x
own={}
for s in seqs:
    for k in ks[s]:
        if k in own:
            a,b=find(s),find(own[k])
            if a!=b: par[b]=a
        else: own[k]=s
comp={}
for s in seqs: comp.setdefault(find(s),set()).update(ks[s])
comps=sorted(comp.values(),key=len,reverse=True)
idx={}
for i,c in enumerate(comps):
    for k in c: idx[k]=i
def member(s):
    v={idx[k] for k in ks[s] if k in idx}
    return v.pop() if len(v)==1 else None
A=[(r1[i],r2[i]) for i in range(len(r1)) if member(r1[i][1])==0]
B=[(r1[i],r2[i]) for i in range(len(r1)) if member(r1[i][1])==1]
assert A and B and not (comps[0]&comps[1])
def ident(pair):
    a,b=pair
    return tuple(sorted((min(a[1],rc(a[1])),min(b[1],rc(b[1])))))
grp={}
for r in B: grp.setdefault(ident(r),[]).append(r)
trace=max(grp.values(),key=len)[0]
rows=A[:len(A)-20]+[trace]*20
p1=OUT/'trace_below_guard.R1.fastq.gz'; p2=OUT/'trace_below_guard.R2.fastq.gz'
with gzip.open(p1,'wt') as f1,gzip.open(p2,'wt') as f2:
    for i,(a,b) in enumerate(rows):
        f1.write(f'@trace:{i} 1:N:0:1\n{a[1]}\n+\n{a[2]}\n')
        f2.write(f'@trace:{i} 2:N:0:1\n{b[1]}\n+\n{b[2]}\n')
man={'source':str(SRC),'components':len(comps),'A_pairs':len(A)-20,'B_copies':20,
 'B_distinct_pairs_in_library':1,'read_derived_only':True,
 'R1_sha256':hashlib.sha256(p1.read_bytes()).hexdigest(),
 'R2_sha256':hashlib.sha256(p2.read_bytes()).hexdigest()}
(OUT/'trace.manifest.json').write_text(json.dumps(man,indent=2)+'\n')
print(json.dumps(man,indent=2))
