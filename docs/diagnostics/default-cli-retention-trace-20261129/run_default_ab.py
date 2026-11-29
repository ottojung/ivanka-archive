#!/usr/bin/env python3
"""Preregistered default-CLI A/B; exact raw wait status, no seeds, no truth."""
import hashlib,json,os,pathlib,time
import subprocess
BASE=pathlib.Path('/tmp/opencode/HxQt-pcr-defaultpath-20261129'); RUNS=BASE/'ab-runs'; RUNS.mkdir(exist_ok=True)
BINS={'B':pathlib.Path('/workspace/ivanka-combined-candidate-20261126/binaries/combined-950fe331'),
'M':BASE/'builds/mech-native','D':BASE/'builds/default-candidate-native'}
DATA=pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117')
CT=BASE/'controls'
CASES=['pcr_jackpot-s001','pcr_jackpot-s002','pcr_jackpot-s003','pcr_jackpot-s004','pcr_jackpot-s012','pcr_jackpot-s015',
'clonal-s000','clonal-s001','minority_30pct-s000','trace_below_guard']
ORDER=[('B','M','D'),('M','D','B'),('D','B','M')]
ENV={'PATH':'/usr/bin:/bin'}
def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def reads(case):
    if case=='trace_below_guard': return CT/'trace_below_guard.R1.fastq.gz',CT/'trace_below_guard.R2.fastq.gz'
    return DATA/case/'reads/R1.fastq.gz',DATA/case/'reads/R2.fastq.gz'
rows=[]
for i,case in enumerate(CASES):
    r1,r2=reads(case)
    for arm in ORDER[i%3]:
        out=RUNS/f'{case}.{arm}.fa'; err=RUNS/f'{case}.{arm}.err'
        with out.open('wb') as so, err.open('wb') as se:
            p=subprocess.Popen([str(BINS[arm]),'--reads1',str(r1),'--reads2',str(r2),'--output',str(out)],env=ENV,stdout=so,stderr=se)
            try:
                _,status,usage=os.wait4(p.pid,0); raw=status; code=os.waitstatus_to_exitcode(status)
            except ChildProcessError:
                raw=None; code=p.wait(); usage=None
        data=out.read_bytes(); stderr=err.read_bytes()
        r={'case':case,'arm':arm,'binary_sha256':sha(BINS[arm]),'raw_wait_status':raw,'exit_code':code,
          'contigs':sum(1 for l in data.splitlines() if l.startswith(b'>')),
          'fasta_bytes':len(data),'fasta_sha256':hashlib.sha256(data).hexdigest(),
          'native_total':next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_NATIVE_FRAGMENT_TOTAL')),None),
          'selection':next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_READ_BACKED_SELECTION')),None)}
        rows.append(r)
        print(case,arm,'raw',raw,'contigs',r['contigs'],r['native_total'],flush=True)
doc={'schema':'ivanka-x0k-default-cli-ab-v1','not_qualification':True,'truth_at_assembler':False,
 'arms':{k:sha(v) for k,v in BINS.items()},'cases':CASES,'records':rows}
(BASE/'default-ab-report.json').write_text(json.dumps(doc,indent=2)+'\n')
