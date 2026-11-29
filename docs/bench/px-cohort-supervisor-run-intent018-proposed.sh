#!/bin/sh
# Proposed s6 run script for PX cohort supervisor under Founder Intent 018.
# Retains watchdog readiness/identity verification and the exclusive worker
# launch path. Removes all available-space queries, reserve thresholds, and
# misleading disk-ready text. Legacy reserve args are not used.
export PATH=/home/lubko/.local/bin:/var/guix/profiles/per-user/puser/guix-profile/bin:/var/guix/profiles/per-user/puser/guix-profile/sbin:/usr/local/bin:/usr/bin:/bin
export PX_CODE=/workspace/ivanka-px-control-cutover
export WATCHDOG_ARMED=1
export PYTHONDONTWRITEBYTECODE=1
test "$(git -C "$PX_CODE" rev-parse HEAD)" = <REPIN_REVIEWED_HEAD> || exit 1
git -C "$PX_CODE" diff --quiet HEAD || exit 1
# Independent private, SHA-receipt-attested assembler registry; never publish it.
export PX_REGISTRY=/workspace/ivanka-exploratory-ten-20261121/private-frozen-ten-pilot-registry-20gib-20261124.json
export PX_ROOT=/workspace/ivanka-exploratory-ten-20261121
# Readiness gate: require watchdog readiness/identity bound to the pinned
# graphroot before starting the supervisor. No filesystem-capacity query.
while :; do
    if PYTHONPATH="$PX_CODE:$PX_CODE/benchmarks" python3 -c '
import json, sys
from fail_closed_guard import heartbeat, watchdog_contract, proc
from pathlib import Path
root = Path(sys.argv[1])
baseline = json.loads((root / "budget-baseline.json").read_bytes())
graphroot = str(Path(baseline["image_store"]).resolve() / "store")
watchdog_contract.require_watchdog_readiness(
    heartbeat.alive_path(root), graphroot=graphroot, snapshot=proc.snapshot)
' "$PX_ROOT" >/dev/null 2>&1; then
        break
    fi
    echo "PX watchdog readiness not satisfied; deferring 60s" >&2
    sleep 60
done
exec /bin/sh "$PX_CODE/scripts/px_cohort_s6_service.sh"
