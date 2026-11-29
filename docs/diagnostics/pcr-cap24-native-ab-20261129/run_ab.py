#!/usr/bin/env python3
"""Preregistered bounded native A/B. Raw exit status via os.wait4, no truth input."""
import hashlib, json, os, pathlib, subprocess, time
BASE = pathlib.Path('/tmp/opencode/HxQt-pcr-cunning-20261129')
RUNS = BASE / 'ab-runs'; RUNS.mkdir(exist_ok=True)
BINS = {
 'B': pathlib.Path('/workspace/ivanka-combined-candidate-20261126/binaries/combined-950fe331'),
 'M': BASE / 'builds/mech-native',
 'C': BASE / 'builds/candidate-native',
}
DATA = pathlib.Path('/workspace/ivanka-synthetic-abundance15-464-20261117')
SEEDS = pathlib.Path('/workspace/ivanka-p1-full464-12d8c72-20261124')
CASES = ['pcr_jackpot-s001','pcr_jackpot-s002','pcr_jackpot-s003','pcr_jackpot-s004',
         'pcr_jackpot-s012','pcr_jackpot-s015','clonal-s000','clonal-s001',
         'discordant-s000','minority_30pct-s000']
ORDER = [('B','M','C'),('M','C','B'),('C','B','M')]
ENV = {'PATH':'/usr/bin:/bin'}
def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
records=[]
for i,case in enumerate(CASES):
    seed=sorted((SEEDS/case).glob('assembly_*/seeds.fasta'))[0]
    for arm in ORDER[i%3]:
        out=RUNS/f'{case}.{arm}.fa'; err=RUNS/f'{case}.{arm}.err'
        start=time.monotonic()
        with out.open('wb') as so, err.open('wb') as se:
            p=subprocess.Popen([str(BINS[arm]),'--reads1',str(DATA/case/'reads/R1.fastq.gz'),
              '--reads2',str(DATA/case/'reads/R2.fastq.gz'),'--seeds',str(seed),'--output',str(out)],
              env=ENV, stdout=so, stderr=se)
            try:
                _, status, usage = os.wait4(p.pid, 0)
                raw_exit = status   # exact raw wait status
                code = os.waitstatus_to_exitcode(status)
            except ChildProcessError:
                raw_exit = None; code = p.wait(); usage = None
        sec=round(time.monotonic()-start,3)
        data=out.read_bytes() if out.exists() else b''
        stderr=err.read_bytes() if err.exists() else b''
        total=next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_NATIVE_FRAGMENT_TOTAL')),None)
        records.append({'case':case,'arm':arm,'binary_sha256':sha(BINS[arm]),
          'raw_wait_status':raw_exit,'exit_code':code,'seconds':sec,
          'peak_rss_kb':usage.ru_maxrss if usage else None,
          'contigs':sum(1 for l in data.splitlines() if l.startswith(b'>')),
          'fasta_bytes':len(data),'fasta_sha256':hashlib.sha256(data).hexdigest() if code==0 else None,
          'native_total':total,
          'selection':next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_READ_BACKED_SELECTION')),None)})
        print(case,arm,'raw',raw_exit,'code',code,'contigs',records[-1]['contigs'],total,flush=True)
doc={'schema':'ivanka-x0k-cap24-native-ab-v1','not_qualification':True,
 'truth_at_assembler':False,'arms':{k:sha(v) for k,v in BINS.items()},
 'binaries':{k:str(v) for k,v in BINS.items()},'cases':CASES,'records':records}
(BASE/'ab-report.json').write_text(json.dumps(doc,indent=2)+'\n')
