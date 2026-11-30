#!/bin/sh
# ONE persistent supervised foreground job runner for exceptional P1/build jobs.
# s6 supervises this single long-lived process, replacing per-grant one-shot
# watchers. No manual per-case grants, no nested detach, no service restart or
# timeout of any active controller. Install by operator/E7V8 only at a safe
# boundary; the runner itself never mutates live STOP/lease/receipt state.
set -eu
: "${PX_JOB_OWNER:?PX_JOB_OWNER must be the single authorized job owner}"
PX_ROOT="${PX_ROOT:-/workspace/ivanka-exploratory-ten-20261121}"
PX_CODE="${PX_CODE:-/workspace/ivanka-px-batch-runner-20261123}"
exec env PYTHONPATH="$PX_CODE:$PX_CODE/benchmarks" python3 \
    -m assembler_bench.px_job_runner \
    --root "$PX_ROOT" --owner "$PX_JOB_OWNER"
