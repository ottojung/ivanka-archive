#!/bin/sh
# s6 service run script for the inert PX cohort supervisor.
# Deploy only after the image agent releases the exclusive PX worker and
# certifies the image/pilot receipts. The probe below never holds the lock
# across a MiCall arm: launch.operate acquires it for each single case.
set -eu
PX_ROOT="${PX_ROOT:-/workspace/ivanka-exploratory-ten-20261121}"
PX_REGISTRY="${PX_REGISTRY:-/workspace/ivanka-px-batch-runner-20261123/benchmarks/assembler_bench/exploratory_candidates.json}"
PX_CODE="${PX_CODE:-/workspace/ivanka-px-batch-runner-20261123}"
LOCK="$PX_ROOT/.global-worker.lock"
STOP="$PX_ROOT/STOP"
exec 9>"$LOCK"
while :; do
    if [ -f "$STOP" ]; then
        # Before waiting: close a TERMINAL campaign reservation through the
        # same worker lock / zero-lease / exact-owner guard, so a failed
        # one-shot cannot leave an idle STOP blocking this service. A live
        # campaign is deferred, never preempted. No signals, no new gate.
        PYTHONPATH="$PX_CODE:$PX_CODE/benchmarks" python3 \
            -m fail_closed_guard.terminal consume --root "$PX_ROOT" \
            >/dev/null 2>&1 || true
        echo "PX STOP present; waiting for worker handoff" >&2
        sleep 2
        continue
    fi
    if flock -n 9; then
        flock -u 9
        cd "$PX_ROOT"
        if PYTHONPATH="$PX_CODE:$PX_CODE/benchmarks" python3 \
            -m assembler_bench.px_execution \
            --registry "$PX_REGISTRY" --root "$PX_ROOT" --check-ready --check-admission; then
            PYTHONPATH="$PX_CODE:$PX_CODE/benchmarks" exec python3 \
                -m assembler_bench.px_execution \
                --registry "$PX_REGISTRY" --root "$PX_ROOT" \
                --supervise --armed
        fi
        echo "PX images, handoffs, or admission not ready; retrying in 5s" >&2
    else
        echo "PX exclusive worker still held; retrying in 5s" >&2
    fi
    sleep 5
done
