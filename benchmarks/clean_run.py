"""Clean existing terminal run arms using the shared opt-in retention policy.

Accept a single run or a directory of runs. Dry-run by default. Never infer
permission to delete from a directory name, an exit code alone, or scratch's
presence. Unknown/unsealed runs are reported rather than guessed.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import time
import subprocess
from collections import Counter

from benchmarks import retained_artifacts as r
from benchmarks.retention_policy import POLICY
from benchmarks.assembler_bench import px_cohort_scheduler as sched
from benchmarks.assembler_bench import px_retention as px
from benchmarks.assembler_bench import px_attempt_retention as attempts
from benchmarks.assembler_bench.exploratory_runtime import pilot
from benchmarks.fail_closed_guard import resource_pool, lease
from benchmarks.fail_closed_guard.teardown import valid_proof
from benchmarks.expanded.micall_lock import exclusive_lock
from benchmarks.migrate_scratch_archives import _active_fds

CID = re.compile(r"[0-9a-f]{64}")


def load(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError("unsafe evidence path")
    return json.loads(path.read_bytes())


class SharedStore:
    """Snapshot the exact shared graph root; refresh during long sweeps."""
    def __init__(self, root):
        self.root = Path(root)
        self.checked = 0
        self.ids = set()
        self.lease_pin = None
        self.latest = {}
        self.reports = None
        self.lease_rows = {}

    def dead(self, cid):
        if not isinstance(cid, str) or not CID.fullmatch(cid):
            return False
        if time.monotonic() - self.checked > 30 or not self.checked:
            if self.root != pilot.ROOT:
                raise ValueError("unknown shared container store")
            env = {k:v for k,v in os.environ.items() if not k.startswith("CONTAINERS_")}
            env["CONTAINERS_STORAGE_CONF"] = str(self.root/"storage.conf")
            if pilot.command(["podman","info","--format","{{.Store.GraphRoot}}"],env) != pilot.STORE:
                raise ValueError("shared graph root differs")
            ids = pilot.command(["podman","ps","-a","--no-trunc","--format","{{.ID}}"],env).splitlines()
            if any(not CID.fullmatch(x) for x in ids):
                raise ValueError("invalid container inventory")
            self.ids = set(ids)
            self.checked = time.monotonic()
        return cid not in self.ids

    def lease_active(self,cid):
        path=self.root/".worker-lease.jsonl"
        st=path.stat()
        pin=(st.st_ino,st.st_size,st.st_mtime_ns)
        if pin!=self.lease_pin:
            self.latest=lease.latest(lease.events(self.root))
            self.lease_rows=attempts._leases(self.root)
            self.lease_pin=pin
        return any(x.get("cid")==cid and x.get("state") not in ("released","reconciled")
                   for x in self.latest.values())

    def launcher_proof(self,receipt):
        self.lease_active("")
        if self.reports is None:
            self.reports=attempts._reports(self.root)
        return attempts._bound_report(self.root,receipt,self.reports,self.lease_rows,
                                      allow_rss_stop=True,allow_success=True)


@contextmanager
def arm_lock(root, key):
    locks = root/"state/parallel-arm-locks"
    if locks.resolve() != locks or not locks.is_dir():
        raise ValueError("missing canonical arm lock directory")
    lock = locks/(hashlib.sha256(key.encode()).hexdigest()+".lock")
    with resource_pool.locked(lock,blocking=False):
        with resource_pool.locked(root/".global-worker.lock",shared=True,blocking=False):
            claim = resource_pool._path(root,key)
            if claim.exists() or claim.is_symlink():
                raise ValueError("active resource claim")
            yield


def verify_local_sources(folder, sources):
    for name, digest in sources.items():
        path = folder/name
        if path.is_relative_to(folder) and path.exists():
            if path.resolve()!=path or not path.is_file() or r._hash(path)!=digest:
                raise ValueError("local source digest differs: "+name)


def sealed_binding(folder, store):
    seal = folder/"terminal_evidence.json"
    doc = load(seal)
    source = doc["source_hashes"]
    evidence = r._load_sealed_evidence(seal,source)
    verify_local_sources(folder,source)
    r.verify_policy_evidence(evidence,seal,folder)
    root = store.root
    if folder.parent == root/"outputs":
        tool, alias = folder.name.rsplit("-PX-",1)
        alias = "PX-"+alias
        ident = f"{tool}-{'physical' if alias.startswith('PX-R') else 'synthetic'}-{alias}"
        arm = sched.arm_from_receipt(root,ident)
        if arm is None or px.arm_output_dir(root,arm)!=folder:
            raise ValueError("no canonical indexed arm")
        receipt = sched.verify_receipt(root,arm)
        if (source.get("receipt")!=r._hash(sched.receipt_path(root,arm))
                or source.get("launcher_log")!=receipt.get("runner_receipt_sha256")):
            raise ValueError("PX terminal seal differs from indexed receipt")
        if receipt["outcome"]=="success":
            final=folder/"conseq.csv"
            if not final.is_file() or r._hash(final)!=receipt["output_sha256"]:
                raise ValueError("PX final is not independently collated")
            for path in (root/"results"/(ident+"-results.json"),
                         root/"diagnostics"/(ident+".json")):
                record=px._verified_json(path)
                if record is None or source.get(path.name)!=r._hash(path):
                    raise ValueError("PX publication evidence differs")
                if path.parent.name=="diagnostics" and (
                        not px.diagnostics_complete(record)
                        or record.get("output_sha256")!=receipt["output_sha256"]):
                    raise ValueError("PX diagnostic evidence incomplete")
        cid = source.get("launcher_container_id")
        return evidence,source,cid,"px:"+ident
    if folder.parent == root/"remap/attempts":
        receipt = load(folder/"receipt.json")
        guard = receipt.get("guard_receipt") or {}
        cid = source.get("container")
        if (source.get("receipt")!=r._hash(folder/"receipt.json")
                or not valid_proof(guard.get("teardown"),cid)
                or guard.get("bound_cid")!=cid):
            raise ValueError("remap terminal proof differs")
        from benchmarks.assembler_bench import remap_runner
        from benchmarks.assembler_bench.remap_pilot_controller import RETENTION_SCHEMA
        payload=dict(receipt)
        if payload.pop("receipt_sha256",None)!=remap_runner.digest(payload):
            raise ValueError("remap receipt digest differs")
        manifest=load(folder/"retention.json")
        if (source.get("retention")!=r._hash(folder/"retention.json")
                or manifest.get("schema")!=RETENTION_SCHEMA
                or manifest.get("receipt_sha256")!=source["receipt"]
                or manifest.get("attempt_dir")!=str(folder)
                or manifest.get("retained") is not True
                or manifest.get("missing_logs")!={}
                or manifest.get("log_integrity_failure")!={}):
            raise ValueError("remap retention manifest differs")
        if source.get("posthoc_score") is not None and source["posthoc_score"]!=r._hash(folder/"posthoc-score.json"):
            raise ValueError("remap score binding differs")
        for name,digest in manifest.get("logs",{}).items():
            p=folder/"logs"/name
            if p.resolve()!=p or r._hash(p)!=digest:
                raise ValueError("remap log binding differs")
        alias=receipt["alias"]
        ident=f"micall-remap-{'physical' if alias.startswith('R') else 'synthetic'}-{alias}"
        return evidence,source,cid,"px:"+ident
    # Ordinary guarded case: require the immutable local case row and its
    # exact terminal guard, not an arbitrary self-asserted CID in a receipt.
    row=load(folder/"case.json")
    proof=(row.get("guard") or {}).get("teardown") or {}
    cid=proof.get("cid")
    if (not isinstance(cid,str) or not CID.fullmatch(cid)
            or not valid_proof(proof,cid)
            or evidence.get("candidate")!=row.get("result")
            or evidence.get("guard")!=row.get("guard")
            or row["result"].get("source_hashes")!=source
            or ("case_sha256" in evidence and evidence["case_sha256"]!=r._hash(folder/"case.json"))):
        raise ValueError("guarded case receipt differs")
    for name in ("argv.json","podman.log","timing.json","bad_cycles.csv"):
        if name in source and not (folder/name).is_file():
            raise ValueError("missing guarded source: "+name)
    ledger=folder.parent/"results.jsonl"
    if ledger.is_file():
        rows=[json.loads(line) for line in ledger.read_text().splitlines() if line.strip()]
        if sum(x==row for x in rows)!=1:
            raise ValueError("case row not in completed ledger")
    return evidence,source,cid,None


def clean_sealed(folder,store,apply=False):
    if folder.resolve()!=folder:
        raise ValueError("noncanonical run directory")
    # Immutable legacy correction requires raw trimmed reads. Do not migrate
    # that special pilot through a generic filter.
    if (folder/"scratch-archive-attestation.json").exists():
        raise ValueError("historical archive attestation needs its own migration")
    if "unicycler" in str(folder) and "H192" in str(folder):
        raise ValueError("legacy H192 input-correction witness")
    evidence,source,cid,key=sealed_binding(folder,store)
    @contextmanager
    def locked():
        if key:
            with arm_lock(store.root,key):
                yield
        else:
            with resource_pool.locked(store.root/".global-worker.lock",shared=True,blocking=False):
                yield
    with locked():
        if sealed_binding(folder,store)!=(evidence,source,cid,key):
            raise ValueError("terminal binding changed")
        if not store.dead(cid) or _active_fds(folder,os.getpid()) is not None:
            raise ValueError("container or writer not proven absent")
        # No currently active lease for the exact CID may survive.
        if store.lease_active(cid):
            raise ValueError("container lease still active")
        if not (folder/"scratch").exists() and "metrics" in evidence:
            r._verify_metrics(evidence["metrics"],folder)
        files,_=r.deletion_plan(folder)
        plan={"path":str(folder),"policy":POLICY,"planned_files":len(files),
              "planned_bytes":sum(p.lstat().st_blocks*512 for p in files if p.lstat().st_nlink==1)}
        if not apply:
            return {**plan,"status":"planned"}
        result=r.terminal_retire(folder,evidence_path=folder/"terminal_evidence.json",
                                 source_hashes=source,container_dead=lambda:store.dead(cid),
                                 compress_tables=False)
        return {**plan,**result,"status":"cleaned"}

def clean_unsealed_px(folder,store,apply=False):
    root=store.root
    tool,alias=folder.name.rsplit("-PX-",1)
    alias="PX-"+alias
    ident=f"{tool}-{'physical' if alias.startswith('PX-R') else 'synthetic'}-{alias}"
    with arm_lock(root,"px:"+ident):
        arm=sched.arm_from_receipt(root,ident)
        if arm is None or px.arm_output_dir(root,arm)!=folder:
            raise ValueError("missing indexed terminal PX receipt")
        receipt=sched.verify_receipt(root,arm)
        cid,_=store.launcher_proof(receipt)
        if store.lease_active(cid) or not store.dead(cid) or _active_fds(folder,os.getpid()) is not None:
            raise ValueError("PX terminal ownership unresolved")
        if receipt["outcome"]=="success":
            # Both external result and diagnostics must already be attested.
            final=folder/"conseq.csv"
            if not final.is_file() or r._hash(final)!=receipt["output_sha256"]:
                raise ValueError("unsealed PX final differs")
            diag=px._verified_json(root/"diagnostics"/(ident+".json"))
            if (px._verified_json(root/"results"/(ident+"-results.json")) is None
                    or not px.diagnostics_complete(diag)
                    or diag["output_sha256"]!=receipt["output_sha256"]):
                raise ValueError("unsealed PX diagnostics incomplete")
        files,_=r.deletion_plan(folder)
        plan={"path":str(folder),"policy":POLICY,"planned_files":len(files),
              "planned_bytes":sum(p.lstat().st_blocks*512 for p in files if p.lstat().st_nlink==1)}
        if not apply:
            return {**plan,"status":"planned"}
        result=px.retire_finished_arm(root,arm,receipt,
                    {"retention_container_id":cid,"runner_receipt_sha256":receipt["runner_receipt_sha256"]},
                    parallel=True)
        if result is None or not result.get("policy_verified"):
            raise ValueError("unsealed PX retirement refused")
        return {**plan,**result,"status":"cleaned"}


def clean_unsealed_guarded(folder, store, apply):
    """Older completed guarded batches may predate terminal seals."""
    batch=folder.parent
    manifest_path=batch/"prepared_manifest.json"
    manifest=load(manifest_path)
    summary=load(batch/"summary.json")
    row=load(folder/"case.json")
    rows=[json.loads(line) for line in (batch/"results.jsonl").read_text().splitlines()
          if line.strip()]
    names=[x["case_id"] for x in rows]
    if (not names or len(set(names))!=len(names)
            or summary.get("cases_completed")!=names
            or summary.get("prepared_manifest_sha256")!=r._hash(manifest_path)
            or summary.get("spawned") is not True
            or names!=manifest["explicit_case_list"][:len(names)]
            or manifest["paths"]["evidence_root"]!=str(batch)
            or manifest["paths"]["lease_root"]!=str(store.root)
            or row["case_id"]!=folder.name or row not in rows):
        raise ValueError("historical guarded batch binding differs")
    guard=row["guard"]
    result=row["result"]
    proof=guard.get("teardown") or {}
    cid=proof.get("cid","")
    if not CID.fullmatch(cid) or not valid_proof(proof,cid):
        raise ValueError("historical guarded teardown absent")
    source=result["source_hashes"]
    verify_local_sources(folder,source)
    for name in ("argv.json","podman.log","timing.json","bad_cycles.csv"):
        if name in source and not (folder/name).is_file():
            raise ValueError("missing guarded source: "+name)
    if source.get("image_id")!=manifest.get("candidate_image"):
        raise ValueError("historical guarded image differs")
    if (folder/"scratch-archive-attestation.json").exists():
        raise ValueError("historical archive attestation needs its own migration")
    with resource_pool.locked(store.root/".global-worker.lock",shared=True,blocking=False):
        active=store.lease_active(cid)
        closed=store.latest.get(guard.get("lease"),{})
        if (active or closed.get("state") not in lease.CLOSED or closed.get("cid")!=cid
                or not store.dead(cid) or _active_fds(folder,os.getpid()) is not None):
            raise ValueError("historical guarded ownership unresolved")
        if result.get("status")=="success":
            if guard.get("status")!="completed" or result.get("container_dead") is not True:
                raise ValueError("historical success lacks terminal proof")
            if "output_sha256" in result:
                metrics={"outputs":{name:{"sha256":digest}
                                    for name,digest in result["output_sha256"].items()}}
            else:
                final=result["final_dominant"]
                if final.get("source_output","conseq.csv")!="conseq.csv":
                    raise ValueError("historical scored output pins scratch")
                metrics={"outputs":{"conseq.csv":{"sha256":final["conseq_csv_sha256"]}}}
            r._verify_metrics(metrics,folder)
        elif result.get("status")!="failed":
            raise ValueError("nonterminal guarded result")
        files,_=r.deletion_plan(folder)
        plan={"path":str(folder),"policy":POLICY,"planned_files":len(files),
              "planned_bytes":sum(p.lstat().st_blocks*512 for p in files if p.lstat().st_nlink==1)}
        if not apply:
            return {**plan,"status":"planned"}
        if "output_sha256" in result:
            from benchmarks.expanded.p0_physical_retention import retain_completed as retain
        else:
            from benchmarks.expanded.p1_synthetic_cohort import retain_terminal as retain
        report=retain(folder,row,{},inspect=lambda _env, ident: not store.dead(ident))
        return {**plan,**report,"status":"cleaned"}


def clean_one(folder,store,apply):
    if folder.resolve()!=folder or not folder.is_dir():
        raise ValueError("unsafe run path")
    if "unicycler" in str(folder) and "H192" in str(folder):
        raise ValueError("legacy H192 input-correction witness")
    if (folder/"terminal_evidence.json").is_file():
        return clean_sealed(folder,store,apply)
    files,_=r.deletion_plan(folder)
    if not files:
        # A directory already conforming requires no authority to delete
        # anything, but is NOT being certified as terminal.
        return {"path":str(folder),"status":"conformant_unverified","planned_files":0}
    if folder.parent==store.root/"outputs":
        return clean_unsealed_px(folder,store,apply)
    if (folder/"case.json").is_file() and (folder.parent/"prepared_manifest.json").is_file():
        return clean_unsealed_guarded(folder,store,apply)
    raise ValueError("unlisted artifacts but no independently bound terminal seal")


FROZEN = Path("/workspace/micall-frozen-seven-20261117")
LEGACY_CONF = Path("/workspace/ivanka-podman-overlay-20261103/storage.conf")


def frozen_store_empty():
    """Original-seven historical store has no remaining container at all."""
    env={k:v for k,v in os.environ.items() if not k.startswith("CONTAINERS_")}
    env["CONTAINERS_STORAGE_CONF"]=str(LEGACY_CONF)
    if not LEGACY_CONF.is_file():
        return False
    graph=subprocess.check_output(["podman","info","--format","{{.Store.GraphRoot}}"],
                                  env=env,text=True,timeout=60).strip()
    if not Path(graph).is_relative_to(LEGACY_CONF.parent):
        raise ValueError("original-seven graph root differs")
    return not subprocess.check_output(["podman","ps","-a","--no-trunc","-q"],
                                       env=env,text=True,timeout=60).strip()


def historical_rows(phase):
    summary=load(phase/"attempt_summary.json")
    if phase.name=="phase-synthetic464":
        ledger=phase/"results.jsonl"
        if (summary.get("cases_attempted")!=summary.get("expected_cases")
                or summary.get("result_sha256")!=r._hash(ledger)):
            raise ValueError("synthetic completed ledger differs")
        for line in ledger.read_text().splitlines():
            row=json.loads(line)
            case=phase/row["id"]
            if not case.is_relative_to(phase) or case.resolve()!=case or load(case/"matrix.json")!=row:
                raise ValueError("synthetic case ledger differs")
            for tool,record in row["results"].items():
                folder=case/tool
                yield folder,record,{"ledger_sha256":summary["result_sha256"],
                    "matrix_sha256":r._hash(case/"matrix.json")},True
    else:
        if not (summary.get("finished") is True or summary.get("ivanka_deferred") is True):
            raise ValueError("physical completion receipt absent")
        for ledger in sorted(phase.glob("*/results.jsonl")):
            digest=r._hash(ledger)
            for line in ledger.read_text().splitlines():
                row=json.loads(line)
                record=row.get("arm") or {}
                if not record.get("artifact_dir"):
                    continue
                folder=Path(record["artifact_dir"])
                if not folder.is_relative_to(phase/"artifacts") or folder.resolve()!=folder:
                    continue
                yield folder,record,{"ledger_sha256":digest},False


def clean_frozen(phase,apply):
    """Completed, locked original-seven phases with an empty original store.

    Earlier runners did not record CIDs. The immutable completion summary,
    exact ledger/arm receipt, held campaign lock, and empty dedicated store
    jointly establish inactivity. Never infer that from an exit code alone.
    """
    with exclusive_lock(phase):
        if not frozen_store_empty():
            raise ValueError("original-seven store is not empty")
        seen=set()
        checked=time.monotonic()
        for folder,record,source,synthetic in historical_rows(phase):
            if folder in seen:
                continue
            seen.add(folder)
            try:
                if folder.resolve()!=folder or not folder.is_dir():
                    raise ValueError("unsafe historical arm")
                if (folder/"scratch-archive-attestation.json").exists():
                    raise ValueError("historical archive attestation needs its own migration")
                if synthetic:
                    if (record.get("podman_stage")!="complete"
                            or load(folder/"execution.json")!=record):
                        raise ValueError("synthetic detached terminal receipt differs")
                    if record.get("status")=="success":
                        final=record["final_dominant"]
                        if final["source_output"]!="conseq.csv":
                            raise ValueError("legacy receipt pins scratch path")
                        metrics={"outputs":{"conseq.csv":{"sha256":final["conseq_csv_sha256"]}}}
                    else:
                        metrics=None
                else:
                    if not (record.get("artifact_retention",{}).get("removed") is True
                            or record.get("terminal_retention",{}).get("retired") is True):
                        raise ValueError("physical terminal retirement not recorded")
                    if (folder/"scratch").exists():
                        raise ValueError("old physical scratch still present")
                    metrics=record.get("metrics")
                if metrics is not None:
                    r._verify_metrics(metrics,folder)
                if _active_fds(folder,os.getpid()) is not None:
                    raise ValueError("historical arm still in use")
                if time.monotonic()-checked>30:
                    if not frozen_store_empty():
                        raise ValueError("original-seven store became active")
                    checked=time.monotonic()
                if (folder/"scratch").exists():
                    if not synthetic:
                        raise ValueError("unexpected scratch")
                    # Preserve scientific finals before filtering, exactly as
                    # with newly finished guarded arms.
                    if apply:
                        r.promote_finals(folder)
                        r.preserve_mapping_diagnostics(folder,source)
                files,_=r.deletion_plan(folder)
                plan={"path":str(folder),"policy":POLICY,"planned_files":len(files),
                    "planned_bytes":sum(p.lstat().st_blocks*512 for p in files if p.lstat().st_nlink==1),
                    **source}
                if apply:
                    result=r.prune_unlisted(folder,container_dead=lambda:True)
                    if metrics is not None:r._verify_metrics(metrics,folder)
                    yield {**plan,**result,"status":"cleaned"}
                else:
                    yield {**plan,"status":"planned"}
            except Exception as exc:
                yield {"path":str(folder),"status":"refused","reason":str(exc)}


def clean_full464(root,apply):
    """The completed, pre-CID full464 controller uses its original lock/store."""
    from benchmarks.expanded.p1_full464_controller import DEFAULT_LOCK, load_committed
    with resource_pool.locked(Path(DEFAULT_LOCK),blocking=False):
        if not frozen_store_empty():
            raise ValueError("original-seven store is not empty")
        manifest=load(root/"run_manifest.json")
        summary=load(root/"attempt_summary.json")
        ledger=root/"results.jsonl"
        rows=[json.loads(line) for line in ledger.read_text().splitlines() if line.strip()]
        names=[row["id"] for row in rows]
        if (manifest["schema"]!="ivanka.p1.full464.candidate-controller.v1"
                or summary["schema"]!=manifest["schema"]
                or summary["result_sha256"]!=r._hash(ledger)
                or summary["cases_attempted"]!=len(rows)
                or len(set(names))!=len(names)
                or names!=manifest["selected_cases"]):
            raise ValueError("full464 completion ledger differs")
        image=manifest["candidate_image"]
        checked=time.monotonic()
        for row in rows:
            folder=root/row["id"]
            try:
                if folder.parent!=root or folder.resolve()!=folder:
                    raise ValueError("unsafe full464 arm")
                receipt=load(folder/"receipt.json")
                if load_committed(folder,receipt["case_hashes"],image)!=row:
                    raise ValueError("full464 committed row differs")
                candidate=row["results"]["ivanka"]
                if (candidate.get("container_dead") is not True
                        or (folder/"scratch").exists()
                        or _active_fds(folder,os.getpid()) is not None):
                    raise ValueError("full464 terminal ownership unresolved")
                seal=folder/"terminal_evidence.json"
                source=load(seal)["source_hashes"]
                evidence=r._load_sealed_evidence(seal,source)
                verify_local_sources(folder,source)
                r.verify_policy_evidence(evidence,seal,folder)
                if time.monotonic()-checked>30:
                    if not frozen_store_empty():
                        raise ValueError("original-seven store became active")
                    checked=time.monotonic()
                files,_=r.deletion_plan(folder)
                plan={"path":str(folder),"policy":POLICY,"planned_files":len(files),
                      "planned_bytes":sum(p.lstat().st_blocks*512 for p in files if p.lstat().st_nlink==1)}
                if apply:
                    result=r.terminal_retire(folder,evidence_path=seal,source_hashes=source,
                                             container_dead=True,compress_tables=False)
                    yield {**plan,**result,"status":"cleaned"}
                else:
                    yield {**plan,"status":"planned"}
            except Exception as exc:
                yield {"path":str(folder),"status":"refused","reason":str(exc)}


def discover(root,shared_root=pilot.ROOT):
    """Never descend into git, inputs, images, or an already identified arm."""
    for parent,dirs,files in os.walk(root,followlinks=False):
        path=Path(parent)
        if (path.parent == shared_root/"outputs" and "-PX-" in path.name
                or path.parent == shared_root/"remap/attempts"):
            dirs[:]=[]
            yield path
            continue
        if "terminal_evidence.json" in files:
            dirs[:]=[]
            yield path
            continue
        if ("case.json" in files and "podman.log" in files
                or "receipt.json" in files and "retention.json" in files
                or "micall_internal_timing.json" in files
                or "execution.json" in files and ("timing.json" in files or "stderr.log" in files)):
            dirs[:]=[]
            yield path
            continue
        dirs[:]=[n for n in dirs if n not in {".git","target","node_modules","__pycache__",
                "scratch","reads","hidden-truth","physical-inputs","venv",".venv","overlay",
                "site","docs","fixtures","tests","src","store","graphroot","build","dist",
                "overlay-images","overlay-layers","overlay-containers","bench-ci-venv"}
                 and not (path/n).is_symlink()]


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--shared-root",type=Path,default=pilot.ROOT)
    args=parser.parse_args(argv)
    root=args.run
    if not root.is_absolute():root=Path.cwd()/root
    if root.resolve()!=root or not root.is_dir():
        parser.error("run path must be a canonical directory")
    store=SharedStore(args.shared_root.resolve())
    totals=Counter()
    def rows():
        if (root.parent==FROZEN and root.name in ("phase-real198",
                "phase-real198-memory-retries","phase-synthetic464")):
            yield from clean_frozen(root,args.apply)
            return
        if root==Path("/workspace/ivanka-p1-full464-12d8c72-20261124"):
            yield from clean_full464(root,args.apply)
            return
        for folder in discover(root,store.root):
            try:
                yield clean_one(folder,store,args.apply)
            except Exception as exc:
                yield {"path":str(folder),"status":"refused","reason":str(exc)}
    for row in rows():
        totals[row["status"]]+=1
        totals["planned_bytes"]+=row.get("planned_bytes",0)
        totals["removed_unlisted_allocated_bytes"]+=row.get("removed_unlisted_allocated_bytes",0)
        print(json.dumps(row,sort_keys=True),flush=True)
    print(json.dumps({"summary":dict(totals),"policy":POLICY,"root":str(root)},sort_keys=True),flush=True)
    return 1 if totals["refused"] else 0


if __name__=="__main__":
    raise SystemExit(main())
