#!/usr/bin/env python3
"""Isolated main-only benchmark history filter; never writes to source or pushes.

Historical OpenPGP packet dates are deliberately retained for re-signatures.
The JSONL audit identifies unsigned originals using their committer timestamp.
The result uses source object alternates until cloned as a standalone repo.
"""
import argparse, functools, json, os, re, subprocess
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('--source',required=True)
p.add_argument('--destination',required=True)
p.add_argument('--tip',required=True)
p.add_argument('--sign',action='store_true')
a=p.parse_args()
source=Path(a.source).resolve()
dest=Path(a.destination).resolve()
if dest.exists(): raise SystemExit('destination must not exist')
def command(args, cwd, data=None, env=None):
    return subprocess.run(['git',*args],cwd=cwd,input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,env=env).stdout
common=Path(command(['rev-parse','--path-format=absolute','--git-common-dir'],source).decode().strip())
if command(['rev-parse','--is-shallow-repository'],source).strip()!=b'false':
    raise SystemExit('full main ancestry required; shallow source refused')
tip=command(['rev-parse',a.tip+'^{commit}'],source).decode().strip()
dest.mkdir(parents=True)
command(['init','--bare','--quiet'],dest)
(dest/'objects/info/alternates').write_text(str(common/'objects')+'\n')
def g(*args,data=None,env=None): return command(list(args),dest,data,env)
def raw(sha): return g('cat-file','commit',sha)
@functools.lru_cache(maxsize=None)
def filtered(tree, path=('site','bench','data')):
    rows=g('ls-tree','-z',tree).split(b'\0')
    out=[]; changed=False
    for row in rows:
        if not row: continue
        meta,name=row.split(b'\t',1)
        mode,kind,oid=meta.split()
        if name==path[0].encode():
            if len(path)==1:
                changed=True; continue
            if kind!=b'tree': raise ValueError('non-tree parent in filter path')
            replacement=filtered(oid.decode(),path[1:])
            if replacement != oid.decode():
                changed=True
                if replacement==empty: continue
                row=b' '.join((mode,kind,replacement.encode()))+b'\t'+name
        out.append(row)
    return g('mktree','--missing','-z',data=b'\0'.join(out)+b'\0' if out else b'').decode().strip() if changed else tree
empty=g('mktree',data=b'').decode().strip()
def parse(blob):
    head,msg=blob.split(b'\n\n',1)
    fields={}
    for line in head.splitlines():
        if line.startswith(b' '): continue
        k,v=line.split(b' ',1)
        fields.setdefault(k,[]).append(v)
    return fields,msg
def ident(value):
    m=re.fullmatch(rb'(.*) <([^<>]*)> (-?\d+ [+-]\d{4})',value)
    if not m: raise ValueError('unparseable identity')
    return [x.decode('utf-8','surrogateescape') for x in m.groups()]
def signature_date(blob, fields):
    lines=blob.split(b'\n\n',1)[0].splitlines()
    for i,line in enumerate(lines):
        if line.startswith(b'gpgsig '):
            sig=[line[7:]]
            for next_line in lines[i+1:]:
                if not next_line.startswith(b' '): break
                sig.append(next_line[1:])
            if sig[0]!=b'-----BEGIN PGP SIGNATURE-----':
                raise ValueError('unsupported original signature type')
            packets=subprocess.run(['gpg','--batch','--list-packets'],input=b'\n'.join(sig)+b'\n',stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout
            dates=re.findall(rb'\bversion [3456], created (\d+),',packets)
            if len(dates)!=1: raise ValueError('cannot uniquely determine signature timestamp')
            return int(dates[0]), 'original-openpgp'
    return int(ident(fields[b'committer'][0])[2].split()[0]), 'original-committer-fallback'
wrapper=dest/'gpg-historical-time'
wrapper.write_text('#!/bin/sh\nexec gpg --faked-system-time "${IVANKA_SIGNING_EPOCH}!" "$@"\n')
wrapper.chmod(0o700)
mapping={}; trees={}; origtrees={}; counts={'unchanged':0,'rewritten':0,'pruned':0,'merges':0}
commits=g('rev-list','--reverse','--topo-order',tip).decode().splitlines()
with (dest/'mapping.jsonl').open('w') as log:
    for i,old in enumerate(commits):
        blob=raw(old); fields,msg=parse(blob)
        ot=fields[b'tree'][0].decode(); nt=filtered(ot)
        parents=[x.decode() for x in fields.get(b'parent',[])]
        newparents=list(dict.fromkeys(mapping[x] for x in parents))
        epoch=None; date_origin=None
        if len(parents)>1: counts['merges']+=1
        # Drop only non-merge commits whose original tree changed, but
        # whose filtered tree equals the filtered parent's tree.
        if len(parents)==1 and ot!=origtrees[parents[0]] and nt==trees[parents[0]]:
            new=newparents[0]; kind='pruned'
        elif nt==ot and newparents==parents:
            new=old; kind='unchanged'
        else:
            kind='rewritten'
            if a.sign:
                env=os.environ.copy()
                for key in ('author','committer'):
                    name,email,date=ident(fields[key.encode()][0])
                    env.update({f'GIT_{key.upper()}_NAME':name,f'GIT_{key.upper()}_EMAIL':email,f'GIT_{key.upper()}_DATE':date})
                epoch,date_origin=signature_date(blob,fields)
                env['IVANKA_SIGNING_EPOCH']=str(epoch)
                args=['-c','gpg.program='+str(wrapper),'commit-tree',nt,'-S']
                for parent in newparents: args+=['-p',parent]
                new=g(*args,data=msg,env=env).decode().strip()
            else:
                # Preserve raw author/committer metadata, encoding and message.
                lines=[b'tree '+nt.encode()]+[b'parent '+x.encode() for x in newparents]
                for k in (b'author',b'committer',b'encoding'):
                    lines.extend(k+b' '+v for v in fields.get(k,[]))
                new=g('hash-object','-t','commit','-w','--stdin',data=b'\n'.join(lines)+b'\n\n'+msg).decode().strip()
            nf,nmsg=parse(raw(new))
            assert nf[b'tree']==[nt.encode()] and nf.get(b'parent',[])==[x.encode() for x in newparents]
            assert nf[b'author']==fields[b'author'] and nf[b'committer']==fields[b'committer'] and nmsg==msg, old
            if a.sign:
                assert b'gpgsig' in nf, old
                verified=subprocess.run(['git','verify-commit','--raw',new],cwd=dest,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stderr
                valid=next(line.split() for line in verified.splitlines() if line.startswith(b'[GNUPG:] VALIDSIG '))
                assert valid[2]==b'08AF2726387BD4A4C87DF1821BEDDF96D7B1BA2B' and int(valid[4])==epoch, (old,valid,epoch)
        mapping[old]=new; trees[old]=nt; origtrees[old]=ot; counts[kind]+=1
        log.write(json.dumps({'old':old,'new':new,'kind':kind,'signature_epoch':epoch,'signature_date_origin':date_origin})+'\n')
        if (i+1)%200==0: print(i+1,len(commits),counts,flush=True)
g('update-ref','refs/heads/main-new',mapping[tip])
assert not g('log','--format=%H','main-new','--','site/bench/data').strip()
assert g('rev-parse','main-new^{tree}').decode().strip()==trees[tip]
summary={'source':tip,'rewritten':mapping[tip],'counts':counts,'signed':a.sign,'historical_signature_dates':a.sign,'new_commits':int(g('rev-list','--count','main-new'))}
(dest/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(summary,flush=True)
