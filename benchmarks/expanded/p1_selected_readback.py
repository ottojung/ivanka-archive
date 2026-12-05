"""Independent progress matrix for an unadopted, witnessed P1 selection.

Never substitute parent-read results for a replacement. Re-score each
terminal from its retained files, use one pinned candidate image throughout,
and report pending arms distinctly from measured failures. This module is
not a qualification gate and cannot adopt the selection.
"""
import argparse
import json
from pathlib import Path

from . import p1_selected_execution as selected
from . import p1_synthetic_readback as original
from . import calibration_readback as calibration
from .p1_full464_controller import DEFAULT_DATA, DEFAULT_FROZEN, PINS, load_frozen, sha256
from scripts import p1_selected_queue as queue

SCHEMA = "ivanka.p1.selected-readback.v1"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def candidate_contract(spec):
    return {"source":spec["candidate_source"],"image":spec["candidate_image"]}


def add(arms, key, result, evidence):
    require(key not in arms,"duplicate measured selected arm")
    arms[key]={"result":result,"evidence":evidence}


def verify_replacement(record, chosen, contract):
    require(selected.matching_record(record,chosen,contract),
            "replacement result does not match selected reads and image")
    proof=selected.verify_existing(record,chosen,contract)
    folder=Path(proof["evidence_root"])
    row=calibration.execution.read(folder/"case.json")
    result=original.verify_row(folder.parent,row,contract["source"],
                               contract["image"],Path(chosen["candidate_root"]),
                               chosen["candidate_sha256"])
    return result,proof


def replacement_record(record, chosen, contract, arms):
    result, proof = verify_replacement(record,chosen,contract)
    add(arms,(chosen["parent"],record["tool"]),result,proof)


def existing_record(entry, chosen, contract):
    require(entry["parent"] == chosen["parent"] and
            all(entry[k]==chosen[k] for k in ("case","candidate_sha256",
                 "candidate_manifest_sha256","input_sha256","plan_sha256")),
            "existing comparator input differs")
    folder=Path(entry["evidence_root"])
    row=calibration.execution.read(folder/"case.json")
    result=original.verify_row(folder.parent,row,contract["source"],
                               contract["image"],Path(chosen["candidate_root"]),
                               chosen["candidate_sha256"])
    proof={"evidence_root":str(folder),"case_sha256":sha256(folder/"case.json"),
           "terminal_sha256":sha256(folder/"terminal_evidence.json"),
           "status":"verified" if result["status"]=="success" else "failed"}
    require(all(entry[k]==proof[k] for k in proof),"existing comparator receipt drift")
    return result,proof


def partial_batch(doc, b, path, index):
    """Read terminal attempts only; never create a batch receipt or resume work."""
    camp_path=path/"campaign.json"
    if not camp_path.is_file():
        return None
    camp=queue.pinned(camp_path,sha256(camp_path))
    require(camp.get("schema")=="ivanka.core.parallel-campaign.v1"
            and camp["owner"]==f'{doc["owner"]}-{index:04d}'
            and camp["armed"] is True
            and camp["candidate_image"]==b["image"]
            and camp["candidate_source_commit"]==b["source"]
            and camp["runner_sha256"]==b["runner_sha256"]
            and camp["receipt_sha256"]==b["receipt_sha256"]
            and camp["explicit_case_list"]==b["cases"],
            "partial campaign identity drift")
    terminals=[]
    for case in b["cases"]:
        home=path/case
        if not home.is_dir():
            continue
        require(not home.is_symlink(),"symlink attempt root")
        attempts=[home,*sorted(home.glob("retry-*"))]
        valid=[]
        for attempt in attempts:
            require(not attempt.is_symlink(),"symlink attempt root")
            result=attempt/"result"
            if queue.core.terminal_summary_valid(result,case):
                valid.append(attempt)
        require(len(valid)<=1,"duplicate terminal attempt")
        if valid:
            terminals.append((case,valid[0]))
    if not terminals:
        return None
    if b["kind"]=="original":
        records,summary=original.collect([str(h/"result") for _,h in terminals],
                                         b["source"],b["image"],evaluate=False)
        require({r["id"] for r in records}=={c for c,_ in terminals},
                "partial original readback roster differs")
        return {"records":records,"summary":summary}
    calibration.campaign_identity(camp,tool=b["tool"],source=b["source"],
        image=b["image"],plan_sha=b["plan_sha256"],receipt_sha=b["receipt_sha256"])
    records=[]
    for case,home in terminals:
        plan=calibration.execution.load_plan(Path(b["plan_path"]),b["plan_sha256"],
                                             Path(original.DEFAULT_DATA),[case])
        record=calibration.verify_attempt(home,camp,case,plan,tool=b["tool"])
        require(record is not None and record["status"] in ("verified","failed"),
                "terminal replacement not independently verified")
        records.append(record)
    return {"records":records}


def completed_lane(doc, root, pin, *, include_partial=False):
    """Yield sealed batches and optionally a separate live terminal snapshot."""
    root=Path(root)
    if not root.exists():
        return
    binding=queue.pinned(root/"lane.json",sha256(root/"lane.json"))
    require(binding=={"schema":queue.SCHEMA,"plan_sha256":pin,"owner":doc["owner"],
                      "qualification_claim":False},"lane binding differs")
    for index,b in enumerate(doc["batches"]):
        path=root/f"batch-{index:04d}"
        receipt=root/f"receipt-{index:04d}.json"
        report=root/f"readback-{index:04d}.json"
        if not receipt.is_file():
            require(not any((root/f"receipt-{j:04d}.json").exists()
                            for j in range(index+1,len(doc["batches"]))),
                    "lane receipt gap")
            if include_partial:
                measured=partial_batch(doc,b,path,index)
                if measured is not None:
                    yield b,path,{**measured,"unsealed_batch":True}
            break
        r=queue.pinned(receipt,sha256(receipt))
        require(r=={"schema":queue.RECEIPT,"plan_sha256":pin,"batch":index,
                    "readback_sha256":sha256(report),
                    "summary_sha256":sha256(path/"controller-summary.json"),
                    "campaign_sha256":sha256(path/"campaign.json"),
                    "qualification_claim":False},"lane terminal digest differs")
        measured=queue.readback(doc,b,path,index)
        require(measured==queue.pinned(report,r["readback_sha256"]),
                "sealed readback differs from independent reconstruction")
        yield b,path,measured


def build_rows(inv, originals, replacement_arms, frozen):
    chosen={r["parent"]:r for r in inv["replacement_candidate_cases"]}
    rows=[]
    for name in sorted(inv["original_candidate_cases"]):
        if name in originals:
            rows.append(originals[name])
    for name,entry in sorted(chosen.items()):
        arms={tool:r["result"] for (parent,tool),r in replacement_arms.items() if parent==name}
        if not arms:
            continue
        evidence={tool:r["evidence"] for (parent,tool),r in replacement_arms.items() if parent==name}
        rows.append({"id":name,"cohort":"synthetic","family":frozen[name]["family"],
                     "input_sha256":entry["input_sha256"],
                     "parent_truth_validation":frozen[name]["truth_validation"],
                     "selected_input":entry["case"],"results":arms,
                     "provenance":{"schema":SCHEMA,"replacement":True,
                                   "parent_rival_reuse":False,"plan_sha256":entry["plan_sha256"],
                                   "arm_evidence":evidence}})
    return rows


def progress(inv, rows, resources=None):
    by_name={r["id"]:r for r in rows}
    original_cases=set(inv["original_candidate_cases"])
    replacements={x["parent"] for x in inv["replacement_candidate_cases"]}
    roster=set(original.BASELINES)|{"ivanka"}
    counts={tool:{"observed":0,"pending":0} for tool in roster}
    pending=[]
    for name in sorted(original_cases|replacements):
        row=by_name.get(name,{})
        # Original rival measurements are already frozen, even if the
        # current candidate has not been run. Replacement arms are not.
        arms=set(row.get("results",{}))
        if name in original_cases:
            arms|=set(original.BASELINES)
        for tool in sorted(roster):
            counts[tool]["observed" if tool in arms else "pending"]+=1
            if tool not in arms:pending.append({"parent":name,"tool":tool})
    compared=[r for r in rows if "ivanka" in r["results"]]
    from .p1_observed_pairs import observed_pairs
    return {"schema":SCHEMA,"cohort_adopted":False,"qualification_claim":False,
            "selected_count":len(original_cases|replacements),
            "candidate_observed":len(compared),
            "original_candidate_observed":len(original_cases&{r["id"] for r in compared}),
            "replacement_candidate_observed":len(replacements&{r["id"] for r in compared}),
            "arm_counts":counts,"pending":pending,
            "sample_progress":original.sample_progress(compared,resources),
            "observed_pair_diagnostics":observed_pairs(compared,original.BASELINES,resources)}


def missing_existing_folder(entry):
    """Only wholly absent evidence qualifies; links or partial records do not."""
    folder=Path(entry["evidence_root"])
    return folder.is_absolute() and folder.resolve()==folder and not folder.exists() and not folder.is_symlink()


def collect(spec, *, include_partial=False, report_missing_existing=False):
    require(spec["schema"]==SCHEMA and spec["qualification_claim"] is False,
            "invalid selected readback request")
    inv=queue.pinned(spec["inventory_path"],spec["inventory_sha256"])
    require(inv["schema"]==selected.SCHEMA and inv["all_witnessed"] and
            inv["cohort_adopted"] is False,"invalid selected inventory")
    candidate=candidate_contract(spec)
    contracts=selected.comparator_contracts()
    choices={r["case"]:r for r in inv["replacement_candidate_cases"]}
    parents={r["parent"]:r for r in choices.values()}
    known=set(inv["original_candidate_cases"])
    originals={}
    arms={}
    prior, _ = original.collect(spec["original_batches"],candidate["source"],
                               candidate["image"],evaluate=False)
    # Prior diagnostic panels can contain original reads of a replacement
    # parent. These are explicitly excluded, never used as replacement data.
    for row in prior:
        if row["id"] in known:
            originals[row["id"]]=row
    missing_existing=[]
    for entry in inv["replacement_rival_completed"]:
        choice=parents[entry["parent"]]
        contract=contracts[entry["tool"]]
        require(all(entry[k]==choice[k] for k in ("case","candidate_sha256",
                 "candidate_manifest_sha256","input_sha256","plan_sha256")),
                "existing comparator input differs")
        if report_missing_existing and missing_existing_folder(entry):
            missing_existing.append({"parent":entry["parent"],"case":entry["case"],
                "tool":entry["tool"],"evidence_root":entry["evidence_root"],
                "case_sha256":entry["case_sha256"],"terminal_sha256":entry["terminal_sha256"]})
            continue
        result,proof=existing_record(entry,choice,contract)
        add(arms,(choice["parent"],entry["tool"]),result,proof)
    for item in spec["calibration_readbacks"]:
        report=queue.pinned(item["path"],item["sha256"])
        require(report["schema"]==calibration.SCHEMA,"unexpected prior report")
        tool=report["tool"]
        for rec in report["records"]:
            require(rec["tool"]==tool,"prior report tool differs")
            choice=choices[rec["case"]]
            replacement_record(rec,choice,candidate if tool=="ivanka" else contracts[tool],arms)
    partial=[]
    for lane in spec["lanes"]:
        doc=queue.pinned(lane["plan_path"],lane["plan_sha256"])
        require(doc["inventory_path"]==spec["inventory_path"] and
                doc["inventory_sha256"]==spec["inventory_sha256"],"lane inventory differs")
        queue.validate(doc,inv)
        for b,path,report in completed_lane(doc,Path(lane["out"]),lane["plan_sha256"],
                                             include_partial=include_partial):
            if report.get("unsealed_batch"):
                partial.append({"path":str(path),"tool":b["tool"],"arms":len(report["records"])})
            tool=b["tool"]
            contract=candidate if tool=="ivanka" else contracts[tool]
            require(b["source"]==contract["source"] and b["image"]==contract["image"],
                    "mixed candidate/rival image")
            if b["kind"]=="original":
                for row in report["records"]:
                    require(row["id"] in known and row["id"] not in originals,
                            "duplicate or wrong selected original row")
                    originals[row["id"]]=row
            else:
                for rec in report["records"]:
                    require(rec["tool"]==tool,"lane readback tool differs")
                    replacement_record(rec,choices[rec["case"]],contract,arms)
    from .calibration_execution import parent_rows
    frozen,_=load_frozen(DEFAULT_FROZEN,PINS["phase-synthetic464/results.jsonl"],
                         parent_rows(Path(DEFAULT_DATA)))
    from assembler_bench.resource_peak import load
    rows=build_rows(inv,originals,arms,frozen)
    report=progress(inv,rows,load(Path(original.DEFAULT_RESOURCES)))
    report["unsealed_batch_snapshots"]=partial
    report["missing_existing_evidence"]=missing_existing
    return rows,report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--spec",type=Path,required=True)
    p.add_argument("--spec-sha256",required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--include-partial",action="store_true",
                   help="Include individually verified terminal runs in an unsealed batch")
    p.add_argument("--report-missing-existing",action="store_true",
                   help="Progress only: report wholly absent historical evidence as pending; never infer a result")
    a=p.parse_args()
    spec=queue.pinned(a.spec,a.spec_sha256)
    rows,report=collect(spec,include_partial=a.include_partial,report_missing_existing=a.report_missing_existing)
    a.out.mkdir(mode=0o700)
    (a.out/"matrix.jsonl").write_text("".join(json.dumps(r,sort_keys=True)+"\n" for r in rows))
    (a.out/"summary.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print("SELECTED_READBACK",report["candidate_observed"],len(report["pending"]),flush=True)


if __name__=="__main__":
    main()
