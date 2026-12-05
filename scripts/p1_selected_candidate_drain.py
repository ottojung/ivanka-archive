"""Bounded drain of only prior candidate lanes after a verified image switch.

No signals, lease retirement, global STOP, rival drain or execution. The
caller must first verify the exact new portable receipt and prepare the
complete successor spec using p1_selected_candidate_switch. Both plans and
all retained rivals are revalidated here. Ready is written only after the old
candidate writers and exact owned leases/claims are closed.
"""
import argparse
import json
from pathlib import Path
import sys
import time

BASE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BASE),str(BASE/"benchmarks")]
from scripts import p1_selected_queue as q  # noqa: E402
from scripts import p1_selected_candidate_switch as switch  # noqa: E402
from scripts import p1_selected_lane_observer as observer  # noqa: E402
from benchmarks.expanded import p1_bounded_pilot_runner as runner  # noqa: E402
from benchmarks.fail_closed_guard import resource_pool,lease  # noqa: E402
from benchmarks.fail_closed_guard.errors import GuardExceeded  # noqa: E402

SCHEMA="ivanka.p1.selected-candidate-drain.v1"


def require(ok,why):
    if not ok:
        raise ValueError(why)


def candidates(spec,inv):
    result={}
    rivals=[]
    for lane in spec["lanes"]:
        doc=q.pinned(lane["plan_path"],lane["plan_sha256"])
        require(doc["inventory_path"]==spec["inventory_path"]
                and doc["inventory_sha256"]==spec["inventory_sha256"],"lane inventory drift")
        q.validate(doc,inv)
        tools={b["tool"] for b in doc["batches"]}
        if tools=={"ivanka"}:
            require(all(b["source"]==spec["candidate_source"]
                        and b["image"]==spec["candidate_image"] for b in doc["batches"]),
                    "candidate identity drift")
            root=Path(lane["out"])
            require(root.is_absolute() and root.resolve()==root
                    and doc["owner"] not in result,"invalid or duplicate candidate lane")
            result[doc["owner"]]=(root,doc,lane["plan_sha256"])
        else:
            require("ivanka" not in tools,"mixed candidate/rival lane")
            rivals.append(lane)
    return result,rivals


def validate(prior,new,contract):
    require(prior["qualification_claim"] is False and new["qualification_claim"] is False
            and prior["inventory_path"]==new["inventory_path"]
            and prior["inventory_sha256"]==new["inventory_sha256"]
            and prior["candidate_source"]!=new["candidate_source"]
            and prior["candidate_image"]!=new["candidate_image"]
            and new["candidate_source"]==contract["source"]
            and new["candidate_image"]==contract["image"],"invalid coherent transition")
    inv=q.pinned(prior["inventory_path"],prior["inventory_sha256"])
    old,rivals=candidates(prior,inv)
    future,retained=candidates(new,inv)
    require(rivals==retained and len(old)==2 and len(future)==2
            and not set(old)&set(future)
            and not {x[0] for x in old.values()} & {x[0] for x in future.values()},
            "rival lane changed or candidate lane overlap")
    unchanged={k:v for k,v in prior.items() if k not in
               ("candidate_source","candidate_image","original_batches","calibration_readbacks","lanes")}
    require({k:v for k,v in new.items() if k not in
               ("candidate_source","candidate_image","original_batches","calibration_readbacks","lanes")}==unchanged
            and new["original_batches"]==[],"successor spec changed unrelated fields")
    expected_reports=[]
    for row in prior["calibration_readbacks"]:
        report=q.pinned(row["path"],row["sha256"])
        if report["tool"]!="ivanka":
            expected_reports.append(row)
    require(new["calibration_readbacks"]==expected_reports,"retained rival reports differ")
    expected_original=set(inv["original_candidate_cases"])
    expected_replacement={r["case"] for r in inv["replacement_candidate_cases"]}
    seen={"original":set(),"replacement":set()}
    for root,doc,_ in future.values():
        require(not root.exists() and not root.is_symlink(),"successor already started")
        for batch in doc["batches"]:
            require(all(batch[k]==contract[k] for k in contract),
                    "successor contract drift")
            key=batch["kind"];cases=set(batch["cases"])
            require(not seen[key]&cases,"duplicate successor arm")
            seen[key]|=cases
    require(seen=={"original":expected_original,"replacement":expected_replacement},
            "incomplete successor roster")
    return old,future


def mark(path,record):
    if path.exists() or path.is_symlink():
        require(path.is_file() and not path.is_symlink(),"invalid drain marker")
        # An existing operator drain remains authoritative. Never overwrite it.
        return
    try:
        resource_pool._create(path,record)
    except FileExistsError:
        require(path.is_file() and not path.is_symlink(),"invalid concurrent drain marker")


def drain_lane(root,doc,pin,record):
    require(root.is_dir() and root.resolve()==root and not root.is_symlink(),"old lane missing")
    want={"schema":q.SCHEMA,"plan_sha256":pin,"owner":doc["owner"],"qualification_claim":False}
    require(q.pinned(root/"lane.json",q.core.sha(root/"lane.json"))==want,"old lane binding drift")
    mark(root/"DRAIN",record)
    # No new batch should start after the outer marker, but a racing dispatch
    # may already have created its directory. Repeat on every poll.
    for i in range(len(doc["batches"])):
        batch=root/f"batch-{i:04d}"
        if batch.is_dir() and not (root/f"receipt-{i:04d}.json").exists():
            require(not batch.is_symlink() and batch.resolve()==batch,"invalid old batch")
            mark(batch/"DRAIN",record)


def owners(lanes):
    return {f'{doc["owner"]}-{i:04d}-{case}' for _,doc,_ in lanes.values()
            for i,b in enumerate(doc["batches"]) for case in b["cases"]}


def closed(lanes,worker_root):
    for root,_,_ in lanes.values():
        if observer.terminal_marker(root) is None:
            return False
        try:
            with resource_pool.locked(root/"lane.lock",blocking=False):
                pass
        except GuardExceeded as exc:
            if exc.reason=="lock_unavailable":return False
            raise
    owned=owners(lanes)
    with resource_pool.locked(worker_root/".resource-pool.lock"):
        if any(e.get("owner") in owned and e.get("state") not in lease.CLOSED
               for e in lease.latest(lease.events(worker_root)).values()):
            return False
        for p in resource_pool._directory(worker_root).glob("*.json"):
            if json.loads(p.read_bytes()).get("lease_owner") in owned:
                return False
    return True


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("prior-spec","new-spec","runner","receipt","portable-plan"):
        p.add_argument("--"+name,type=Path,required=True)
        p.add_argument("--"+name+"-sha256",required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--wait-seconds",type=int,default=2700)
    p.add_argument("--armed",action="store_true")
    a=p.parse_args()
    require(1<=a.wait_seconds<=3600,"bounded wait required")
    prior=q.pinned(a.prior_spec,a.prior_spec_sha256)
    new=q.pinned(a.new_spec,a.new_spec_sha256)
    contract=switch.candidate(a.receipt,a.receipt_sha256,a.runner,a.runner_sha256,
        portable_plan_path=a.portable_plan,portable_plan_pin=a.portable_plan_sha256)
    old,future=validate(prior,new,contract)
    record={"schema":SCHEMA,"qualification_claim":False,"prior_spec_sha256":a.prior_spec_sha256,
            "new_spec_sha256":a.new_spec_sha256,"old_owners":sorted(old),
            "new_owners":sorted(future),"new_image":contract["image"],
            "new_source":contract["source"]}
    print(json.dumps(record,sort_keys=True),flush=True)
    # Independently re-inspect the local immutable image before touching
    # prior lanes. A valid historical COPY receipt is not proof it still exists.
    portable=q.pinned(a.portable_plan,a.portable_plan_sha256)
    row=next(x for x in portable["candidates"] if x["source_commit"]==contract["source"])
    env=runner.pinned_podman_env()
    runner.verify_image_contract(contract["image"],contract["source"],env=env,
                                 image_manifest=runner.portable_image_contract(row))
    layer=runner.verify_image_layer_contract(contract["image"],env=env,
           graphroot=runner.SHARED_PX_BOUNDARY["graphroot"],expected_sha=row["portable_binary_sha256"])
    require(layer["verified"],"live successor image layer not verified")
    if not a.armed:return 0
    require(a.out.is_absolute() and a.out.resolve()==a.out and not a.out.exists(),
            "fresh drain evidence root required")
    a.out.mkdir(mode=0o700)
    resource_pool._create(a.out/"requested.json",record)
    deadline=time.monotonic()+a.wait_seconds
    worker=Path(q.core.runner.DEFAULT_LEASE_ROOT)
    while time.monotonic()<deadline:
        for root,doc,pin in old.values():
            drain_lane(root,doc,pin,record)
        if closed(old,worker):
            resource_pool._create(a.out/"ready.json",record)
            print("OLD_CANDIDATE_DRAIN_VERIFIED",flush=True)
            return 0
        time.sleep(3)
    resource_pool._create(a.out/"timeout.json",record)
    print("CANDIDATE_DRAIN_TIMEOUT",flush=True)
    return 2


if __name__=="__main__":
    raise SystemExit(main())
