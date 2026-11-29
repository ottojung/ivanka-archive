#!/usr/bin/env python3
import hashlib,json,os,pathlib,subprocess,time
BASE=pathlib.Path('/tmp/opencode/HxQt-pcr-cunning-20261129'); RUNS=BASE/'unseeded-runs'; RUNS.mkdir(exist_ok=True)
BINS={'B':pathlib.Path('/workspace/ivanka-combined-candidate-20261126/binaries/combined-950fe331'),
'M':BASE/'builds/mech-native','C':BASE/'builds/candidate-native'}
DATA=pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117')
CASES=['pcr_jackpot-s001','pcr_jackpot-s002','pcr_jackpot-s003','pcr_jackpot-s004','pcr_jackpot-s012','pcr_jackpot-s015',
'clonal-s000','clonal-s001','discordant_pairs-s000','minority_30pct-s000']
ENV={'PATH':'/usr/bin:/bin'}
def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
rows=[]
for case in CASES:
    for arm in ('B','M','C'):
        out=RUNS/f'{case}.{arm}.fa'; err=RUNS/f'{case}.{arm}.err'
        with out.open('wb') as so, err.open('wb') as se:
            p=subprocess.Popen([str(BINS[arm]),'--reads1',str(DATA/case/'reads/R1.fastq.gz'),
             '--reads2',str(DATA/case/'reads/R2.fastq.gz'),'--output',str(out)],env=ENV,stdout=so,stderr=se)
            try: _,status,usage=os.wait4(p.pid,0); raw=status; code=os.waitstatus_to_exitcode(status)
            except ChildProcessError: raw=None; code=p.wait(); usage=None
        data=out.read_bytes(); stderr=err.read_bytes()
        rows.append({'case':case,'arm':arm,'binary_sha256':sha(BINS[arm]),'raw_wait_status':raw,'exit_code':code,
          'contigs':sum(1 for l in data.splitlines() if l.startswith(b'>')),
          'fasta_sha256':hashlib.sha256(data).hexdigest(),'fasta_bytes':len(data),
          'native_total':next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_NATIVE_FRAGMENT_TOTAL')),None),
          'selection':next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_READ_BACKED_SELECTION')),None)})
doc={'schema':'ivanka-x0k-cap24-default-path-v1','not_qualification':True,'truth_at_assembler':False,'records':rows}
(BASE/'unseeded-report.json').write_text(json.dumps(doc,indent=2)+'\n')
print('all raw 0',all(r['raw_wait_status']==0 for r in rows))
for c in CASES:
    rs=[r for r in rows if r['case']==c]
    print(c,' '.join(f"{r['arm']}:{r['contigs']}/{r['fasta_sha256'][:8]}" for r in rs),'B==C',rs[0]['fasta_sha256']==rs[2]['fasta_sha256'])
