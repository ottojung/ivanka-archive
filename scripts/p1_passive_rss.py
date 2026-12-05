"""Read-only attribution of separately sampled RSS for active core P1 arms.

This diagnostic never changes guard decisions, measurements, claims or
containers. A sample is not an exact peak or qualifying RAM observation.
Only exact active lease CID/init identity is considered. Missing, raced or
unclassifiable members are never assigned a guessed program name.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

BASE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BASE),str(BASE/"benchmarks")]
from benchmarks.fail_closed_guard import binding, heartbeat, lease, proc, resource_pool, startup, tree  # noqa: E402
from benchmarks.fail_closed_guard.errors import GuardExceeded  # noqa: E402
from benchmarks.expanded import p1_bounded_pilot_runner as runner  # noqa: E402

SCHEMA="ivanka.p1.passive-rss-attribution.v1"
UNKNOWN="unknown"


def program(pid, record, root=Path("/proc")):
    """Attribute by kernel executable basename, checking immutable identity."""
    p=root/str(pid)
    try:
        first=proc._stat(p)
        ns=(p/"ns/pid").stat().st_ino
        exe=os.readlink(p/"exe")
        second=proc._stat(p)
        again=(p/"ns/pid").stat().st_ino
        if (first[3],ns)!=(second[3],again) or (first[3],ns)!=(record["starttime"],record["pid_ns"]):
            return UNKNOWN
        name=Path(exe).name
        # Only executable names, never arbitrary path or command line.
        if not re.fullmatch(r"[A-Za-z0-9_.+-]{1,80}",name):
            return UNKNOWN
        return name
    except (OSError,ValueError,IndexError):
        return UNKNOWN


def attribute(table, bound, *, executable=program):
    pid=startup.locate(bound,table)
    members=tree.members(table,pid,bound["fingerprint"])
    used=tree.rss_bytes(table,members,anchor_pid=pid)
    by_program=Counter()
    for member in sorted(members):
        r=table[member]
        if tree.proven_exited_member(member,r,pid):
            continue
        by_program[executable(member,r)]+=r["rss"]
    if sum(by_program.values())!=used:
        raise GuardExceeded("measurement_unavailable")
    return {"tree_rss_bytes":used,"member_count":len(members),
            "rss_by_executable_bytes":dict(sorted(by_program.items()))}


def claims(root):
    result={}
    for path in sorted(resource_pool._directory(root).glob("*.json")):
        try:
            row=json.loads(path.read_bytes())
        except FileNotFoundError:
            continue
        if row["request"]["key"].startswith("core:"):
            result[row["lease_id"]]=row
    return result


def collect(root,env,*,owners=claims,events=lease.events,snapshot=proc.snapshot,
            inspect=binding.inspect_pid_if_live,executable=program):
    # One shared snapshot for all selected leases. The ordinary guard continues
    # to sample independently; this is low-frequency diagnostic attribution.
    active=owners(root)
    journal=lease.latest(events(root))
    ready={}
    for ident,c in active.items():
        event=journal.get(ident,{})
        if (event.get("state")!="active" or event.get("mode")!="pilot"
                or event.get("owner")!=c["lease_owner"]
                or not isinstance(event.get("cid"),str)
                or not binding.CID.fullmatch(event["cid"])
                or type(event.get("pid")) is not int or event["pid"]<=0
                or not isinstance(event.get("fingerprint"),list)
                or len(event["fingerprint"])!=2):
            continue
        try:
            if inspect(event["cid"],env)==event["pid"]:
                ready[ident]=event
        except (GuardExceeded,OSError,subprocess.SubprocessError):
            continue
    if not ready:
        return []
    table=snapshot()
    results=[]
    for ident,e in ready.items():
        c=active[ident]
        try:
            controller=c["controller"]
            if heartbeat.identity(controller["pid"],table)!=controller:
                continue
            bound={"cid":e["cid"],"pid":e["pid"],"fingerprint":e["fingerprint"],
                   "starttime":e["fingerprint"][0],"pid_ns":e["fingerprint"][1]}
            row=attribute(table,bound,executable=executable)
            if inspect(e["cid"],env)!=e["pid"]:
                continue
            results.append({"schema":SCHEMA,"qualification_claim":False,
                            "lease":ident,"owner":e["owner"],"cid":e["cid"],
                            "sampled_at_utc":time.time(),**row})
        except (GuardExceeded,OSError,subprocess.SubprocessError):
            continue
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--seconds",type=int,default=1200)
    p.add_argument("--interval",type=float,default=10)
    a=p.parse_args()
    if not 1<=a.seconds<=3600 or not 5<=a.interval<=60:
        p.error("bounded duration and low-frequency interval required")
    root=Path(runner.SHARED_PX_BOUNDARY["worker_root"])
    env=runner.pinned_podman_env()
    deadline=time.monotonic()+a.seconds
    with a.out.open("x") as f:
        while time.monotonic()<deadline:
            for row in collect(root,env):
                f.write(json.dumps(row,sort_keys=True)+"\n")
            f.flush()
            time.sleep(min(a.interval,max(0,deadline-time.monotonic())))


if __name__=="__main__":
    main()
