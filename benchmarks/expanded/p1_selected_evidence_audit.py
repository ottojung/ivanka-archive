"""Read-only replay and inventory of selected replacement evidence.

Selection is still unadopted. Verify the exact chosen witness against its
pinned historical report, actual terminal files and actual covered consensus.
Missing evidence is reported explicitly; never substitute another attempt or
alter the selection. The report also inventories existing rival evidence for
operators considering scratch reclamation.
"""
import argparse
import json
from pathlib import Path
from collections import Counter

from . import p1_selected_execution as selected
from . import p1_admission_inventory as inventory
from . import p1_selected_readback as readback
from . import p1_admission as admission
from . import p1_full464_controller as controller
from scripts import p1_selected_queue as queue

SCHEMA="ivanka.p1.selected-evidence-audit.v1"


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def checked_match(chosen, witness, reports):
    require(witness["case"]==chosen["case"] and witness["plan_sha256"]==chosen["plan_sha256"]
            and witness["input_sha256"]==chosen["input_sha256"]
            and witness["sha256"]==chosen["candidate_sha256"]
            and witness["candidate_manifest_sha256"]==chosen["candidate_manifest_sha256"],
            "selected witness does not bind exact input")
    fields={"case":"case","tool":"tool","image_sha256":"image",
            "case_sha256":"case_sha256","terminal_sha256":"terminal_sha256",
            "evidence_root":"evidence_root","plan_sha256":"plan_sha256",
            "candidate_manifest_sha256":"candidate_manifest_sha256"}
    matches=[r for r in reports if all(witness[k]==r.get(v) for k,v in fields.items())
             and r.get("parent")==chosen["parent"] and r.get("status")=="verified"
             and r.get("candidate_sha256")==chosen["candidate_sha256"]]
    # A progressive snapshot can repeat exactly the same immutable record.
    # This is not a new measurement; never choose among different records.
    require(matches and all(r==matches[0] for r in matches),
            "chosen witness source absent or ambiguous")
    return matches[0]


def verify_witness(chosen,witness,records,*,verify=selected.verify_existing,
                   assess=admission.assess):
    row=checked_match(chosen,witness,records)
    contract={"source":row["source_commit"],"image":row["image"]}
    proof=verify(row,chosen,contract)
    folder=Path(proof["evidence_root"])
    data=Path(chosen["candidate_root"])/chosen["case"]
    score=assess(folder,data/"hidden-truth/haplotypes.fasta",
                 expected_output=witness["output_sha256"],
                 expected_truth=chosen["candidate_sha256"]["hidden-truth/haplotypes.fasta"])
    require(score==row["admission"] and score["pass"] is True
            and score["truths"]==witness["truths"],
            "selected witness alignment differs")
    return {"status":"verified","tool":row["tool"],"case":chosen["case"],
            "source":contract["source"],"image":contract["image"],**proof}


def audit(selection_path,selection_pin,inventory_path,inventory_pin,original_path,
          *,parent=Path(controller.DEFAULT_DATA)):
    doc=selected.selection(selection_path,selection_pin,parent,original_path)
    inv=queue.pinned(inventory_path,inventory_pin)
    require(inv["schema"]==selected.SCHEMA and inv["selection_sha256"]==selection_pin
            and inv["all_witnessed"] is True and inv["cohort_adopted"] is False,
            "selected execution inventory differs")
    originals={r["parent"] for r in doc["rows"] if r["status"]=="original_witness"}
    replacements={r["parent"]:r["replacement"] for r in doc["rows"]
                  if r["status"]=="replacement_witness"}
    choices={r["parent"]:r for r in inv["replacement_candidate_cases"]}
    require(originals==set(inv["original_candidate_cases"])
            and set(replacements)==set(choices)
            and len(choices)==len(inv["replacement_candidate_cases"]),
            "selected input roster differs")
    reports=[]
    for path,pin in doc["calibration_readback_sha256"].items():
        reports.extend(inventory.read_pinned(path,pin)["records"])
    witness_rows={}
    for parent_id,witness in sorted(replacements.items()):
        try:
            result=verify_witness(choices[parent_id],witness,reports)
        except (ValueError,OSError,KeyError,TypeError) as exc:
            result={"status":"unverified","reason":type(exc).__name__+": "+str(exc)[:250]}
        witness_rows[parent_id]={"expected_evidence_root":witness["evidence_root"],
            "expected_case_sha256":witness["case_sha256"],
            "expected_terminal_sha256":witness["terminal_sha256"],**result}
    rival_rows=[]
    contracts=selected.comparator_contracts()
    for entry in inv["replacement_rival_completed"]:
        try:
            result,proof=readback.existing_record(entry,choices[entry["parent"]],contracts[entry["tool"]])
            row={"status":"verified_terminal","outcome":result["status"],"proof":proof}
        except (ValueError,OSError,KeyError,TypeError) as exc:
            row={"status":"absent" if readback.missing_existing_folder(entry) else "unverified",
                 "reason":type(exc).__name__+": "+str(exc)[:250]}
        rival_rows.append({"parent":entry["parent"],"tool":entry["tool"],
             "expected_evidence_root":entry["evidence_root"],
             "expected_case_sha256":entry["case_sha256"],
             "expected_terminal_sha256":entry["terminal_sha256"],**row})
    return {"schema":SCHEMA,"qualification_claim":False,"cohort_adopted":False,
            "selection_sha256":selection_pin,"inventory_sha256":inventory_pin,
            "original_registry_sha256":doc["original_admission_sha256"],
            "calibration_readback_sha256":doc["calibration_readback_sha256"],
            "original_witnesses_replayed_here":False,
            "original_witnessed_count":len(originals),
            "replacement_witnesses":witness_rows,"existing_rivals":rival_rows,
            "replacement_witness_counts":dict(Counter(r["status"] for r in witness_rows.values())),
            "existing_rival_counts":dict(Counter(r["status"] for r in rival_rows))}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--selection",type=Path,required=True)
    p.add_argument("--selection-sha256",required=True)
    p.add_argument("--inventory",type=Path,required=True)
    p.add_argument("--inventory-sha256",required=True)
    p.add_argument("--original-registry",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    report=audit(a.selection,a.selection_sha256,a.inventory,a.inventory_sha256,a.original_registry)
    with a.out.open("x") as f:
        json.dump(report,f,sort_keys=True,indent=2); f.write("\n")
    print("SELECTED_EVIDENCE_AUDIT",report["replacement_witness_counts"],
          report["existing_rival_counts"],flush=True)
    return int(any(r["status"]!="verified" for r in report["replacement_witnesses"].values())
               or any(r["status"]!="verified_terminal" for r in report["existing_rivals"]))


if __name__=="__main__":
    raise SystemExit(main())
