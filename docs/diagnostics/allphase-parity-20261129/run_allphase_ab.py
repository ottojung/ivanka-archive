#!/usr/bin/env python3
"""Preregistered default-CLI A/B with exact raw exit status and runtime."""
import hashlib,json,os,pathlib,statistics,subprocess,time
BASE=pathlib.Path('/tmp/opencode/HxQt-pcr-defaultpath-20261129'); RUNS=BASE/'allphase-runs'; RUNS.mkdir(exist_ok=True)
BINS={'B':pathlib.Path('/workspace/ivanka-combined-candidate-20261126/binaries/combined-950fe331'),
'D':BASE/'builds/default-candidate-native','A':BASE/'builds/allphase-native'}
DATA=pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117'); CT=BASE/'controls'
CASES=['pcr_jackpot-s001','pcr_jackpot-s002','pcr_jackpot-s003','pcr_jackpot-s004','pcr_jackpot-s012','pcr_jackpot-s015',
'clonal-s000','clonal-s001','minority_30pct-s000','trace_below_guard']
ORDER=[('B','D','A'),('D','A','B'),('A','B','D')]
ENV={'PATH':'/usr/bin:/bin'}
def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def reads(c):
    return (CT/'trace_below_guard.R1.fastq.gz',CT/'trace_below_guard.R2.fastq.gz') if c=='trace_below_guard' else (DATA/c/'reads/R1.fastq.gz',DATA/c/'reads/R2.fastq.gz')
rows=[]
for i,c in enumerate(CASES):
    r1,r2=reads(c)
    for arm in ORDER[i%3]:
        out=RUNS/f'{c}.{arm}.fa'; err=RUNS/f'{c}.{arm}.err'; start=time.monotonic()
        with out.open('wb') as so,err.open('wb') as se:
            p=subprocess.Popen([str(BINS[arm]),'--reads1',str(r1),'--reads2',str(r2),'--output',str(out)],env=ENV,stdout=so,stderr=se)
            try: _,status,usage=os.wait4(p.pid,0); raw=status; code=os.waitstatus_to_exitcode(status)
            except ChildProcessError: raw=None; code=p.wait(); usage=None
        sec=round(time.monotonic()-start,3); data=out.read_bytes(); stderr=err.read_bytes()
        r={'case':c,'arm':arm,'binary_sha256':sha(BINS[arm]),'raw_wait_status':raw,'exit_code':code,
        'seconds':sec,'peak_rss_kb':usage.ru_maxrss if usage else None,
        'contigs':sum(1 for l in data.splitlines() if l.startswith(b'>')),'fasta_bytes':len(data),
        'fasta_sha256':hashlib.sha256(data).hexdigest(),
        'native_total':next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_NATIVE_FRAGMENT_TOTAL')),None),
        'selection':next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_READ_BACKED_SELECTION')),None)}
        rows.append(r); print(c,arm,'raw',raw,'sec',sec,'contigs',r['contigs'],r['native_total'],flush=True)
doc={'schema':'ivanka-x0k-allphase-default-ab-v1','not_qualification':True,'truth_at_assembler':False,
'arms':{k:sha(v) for k,v in BINS.items()},'cases':CASES,'records':rows,
'runtime':{k:{'mean_seconds':round(statistics.mean(r['seconds'] for r in rows if r['arm']==k),4),
'median_seconds':round(statistics.median(r['seconds'] for r in rows if r['arm']==k),4),
'mean_peak_rss_kb':round(statistics.mean(r['peak_rss_kb'] for r in rows if r['arm']==k),1)} for k in 'BDA'}}
(BASE/'allphase-ab-report.json').write_text(json.dumps(doc,indent=2)+'\n')
print(json.dumps(doc['runtime'],indent=2))
