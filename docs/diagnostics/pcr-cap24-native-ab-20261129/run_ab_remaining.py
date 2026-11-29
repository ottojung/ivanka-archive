#!/usr/bin/env python3
"""Continue preregistered A/B for the two corrected negative controls."""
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
CASES = ['discordant_pairs-s000','minority_30pct-s000']
ORDER = [('B','M','C'),('M','C','B')]
ENV = {'PATH':'/usr/bin:/bin'}
def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
records=[]
for i,case in enumerate(CASES):
    seed=sorted((SEEDS/case).glob('assembly_*/seeds.fasta'))[0]
    for arm in ORDER[i%2]:
        out=RUNS/f'{case}.{arm}.fa'; err=RUNS/f'{case}.{arm}.err'
        start=time.monotonic()
        with out.open('wb') as so, err.open('wb') as se:
            p=subprocess.Popen([str(BINS[arm]),'--reads1',str(DATA/case/'reads/R1.fastq.gz'),
              '--reads2',str(DATA/case/'reads/R2.fastq.gz'),'--seeds',str(seed),'--output',str(out)],
              env=ENV, stdout=so, stderr=se)
            try:
                _, status, usage = os.wait4(p.pid, 0); raw=status; code=os.waitstatus_to_exitcode(status)
            except ChildProcessError:
                raw=None; code=p.wait(); usage=None
        sec=round(time.monotonic()-start,3)
        data=out.read_bytes(); stderr=err.read_bytes()
        total=next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_NATIVE_FRAGMENT_TOTAL')),None)
        rec={'case':case,'arm':arm,'binary_sha256':sha(BINS[arm]),'raw_wait_status':raw,'exit_code':code,
          'seconds':sec,'peak_rss_kb':usage.ru_maxrss if usage else None,
          'contigs':sum(1 for l in data.splitlines() if l.startswith(b'>')),
          'fasta_bytes':len(data),'fasta_sha256':hashlib.sha256(data).hexdigest() if code==0 else None,
          'native_total':total,
          'selection':next((l.decode() for l in stderr.splitlines() if l.startswith(b'IVANKA_READ_BACKED_SELECTION')),None)}
        records.append(rec)
        print(case,arm,'raw',raw,'code',code,'contigs',rec['contigs'],total,flush=True)
doc=json.loads((BASE/'ab-report.json').read_text())
doc['records'].extend(records)
doc['cases']=sorted({r['case'] for r in doc['records']})
doc['control_id_amendment']='discordant-s000 corrected to discordant_pairs-s000 before any arm for that case'
(BASE/'ab-report.json').write_text(json.dumps(doc,indent=2)+'\n')
