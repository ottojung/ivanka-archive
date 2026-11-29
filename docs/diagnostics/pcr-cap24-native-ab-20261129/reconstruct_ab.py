#!/usr/bin/env python3
"""Rebuild aggregate report from retained per-invocation outputs and raw logs.

All 30 invocations completed with raw wait status 0 as printed to the logs;
the two runner scripts failed only while writing the final aggregate JSON.
No arm is rerun.
"""
import hashlib, json, pathlib, re
BASE=pathlib.Path('/tmp/opencode/HxQt-pcr-cunning-20261129')
RUNS=BASE/'ab-runs'
BINS={'B':pathlib.Path('/workspace/ivanka-combined-candidate-20261126/binaries/combined-950fe331'),
      'M':BASE/'builds/mech-native','C':BASE/'builds/candidate-native'}
def sha(p): return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
raw={}
for fn in ('logs/run_ab.log','logs/run_ab_remaining.log'):
    for line in (BASE/fn).read_text().splitlines():
        m=re.match(r'(\S+) ([BMC]) raw (\S+) code (\S+) contigs (\d+) (.*)$',line)
        if m: raw[(m.group(1),m.group(2))]=(int(m.group(3)),int(m.group(4)),int(m.group(5)),m.group(6))
records=[]
for (case,arm),(rstatus,code,contigs,total) in sorted(raw.items()):
    data=(RUNS/f'{case}.{arm}.fa').read_bytes(); err=(RUNS/f'{case}.{arm}.err').read_bytes()
    native=next((l.decode() for l in err.splitlines() if l.startswith(b'IVANKA_NATIVE_FRAGMENT_TOTAL')),None)
    sel=next((l.decode() for l in err.splitlines() if l.startswith(b'IVANKA_READ_BACKED_SELECTION')),None)
    records.append({'case':case,'arm':arm,'binary_sha256':sha(BINS[arm]),'raw_wait_status':rstatus,
      'exit_code':code,'contigs':contigs,'fasta_bytes':len(data),'fasta_sha256':hashlib.sha256(data).hexdigest(),
      'native_total':native or (None if total=='None' else total),'selection':sel})
doc={'schema':'ivanka-x0k-cap24-native-ab-v1','not_qualification':True,'truth_at_assembler':False,
 'arms':{k:sha(v) for k,v in BINS.items()},'invocations':len(records),
 'cases':sorted({r['case'] for r in records}),
 'note':'Raw wait statuses from retained runner logs; final aggregate write failed after all arms, reconstructed from retained FASTAs/stderr without rerunning any arm. Wall/RSS not retained.',
 'control_id_amendment':'discordant-s000 corrected to discordant_pairs-s000 before that case ran',
 'records':records}
(BASE/'ab-report.json').write_text(json.dumps(doc,indent=2)+'\n')
print('invocations',len(records),'all raw 0',all(r['raw_wait_status']==0 for r in records))
for c in doc['cases']:
    rs=[r for r in records if r['case']==c]
    print(c, ' '.join(f"{r['arm']}:{r['contigs']}/{r['fasta_sha256'][:8]}" for r in rs))
