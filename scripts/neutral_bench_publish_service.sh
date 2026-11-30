#!/bin/sh
# Neutral Assembler Bench publication service.
#
# Replace the retired pinned publisher with the current neutral
# publication path. No benchmark execution, Podman, MiCall source or frozen
# evidence is touched: this only republishes already verified measurements.
set -eu
export PATH=/var/guix/profiles/per-user/puser/guix-profile/bin:/run/current-system/profile/bin:/home/lubko/.local/bin:/command:/usr/bin:/bin
export LD_LIBRARY_PATH=/gnu/store/fsgq601xi8k99r0dfgfvspx1qx60j5x2-profile/lib

R=/workspace/micall-frozen-seven-20261117
WEB="$R/live-comparator-pages"
# The publisher code is the same clean checkout that is published, so the
# service always uses the merged main version rather than a worktree pin.
REPO=${REPO:-"$WEB"}
LOG="$R/comparator-services/neutral-publisher.log"
PY="$R/bench-ci-venv/bin/python"
SYN_SOURCE=/workspace/ivanka-synthetic-v4-20261117
Q=/workspace/ivanka-caps-qualification-20261119
# Read-only PX receipt root: ingestion never launches or interrupts workers.
PX_ROOT=/workspace/ivanka-exploratory-ten-20261121
PX_REGISTRY="$PX_ROOT/private-frozen-ten-pilot-registry-20gib-20261124.json"
# Coordinator-owned canonical remap publication registry. The publisher only
# reads it; it is never installed, rewritten or defaulted by this script.
REMAP_PUBLICATION_REGISTRY=${REMAP_PUBLICATION_REGISTRY:-}
PX_STORAGE_CONF="$PX_ROOT/storage.conf"
export PX_STORAGE_CONF
REAL_DATA=/workspace/denovo-example-io-1

mkdir -p "$R/comparator-services"
while :; do
  # Keep the child out of an OR-list: POSIX shells suppress errexit there.
  # The parent records the exit status and retries on the next cycle.
  set +e
  (
    set -eu
    flock -n 9 || exit 0
    # The neutral publisher source must be a clean current-main checkout.
    if [ -n "$(git -C "$REPO" status --porcelain)" ]; then
      echo "NEUTRAL_PUBLISHER_SOURCE_DRIFT"; exit 3
    fi
    # The checkout is dedicated to this publisher. Only after proving it
    # clean under our lock may we roll back a failed cycle's own edits.
    if [ -n "$(git -C "$WEB" status --porcelain)" ]; then
      echo "NEUTRAL_PUBLISHER_CHECKOUT_DRIFT"; exit 3
    fi
    trap '
      rc=$?
      if [ "$rc" -ne 0 ]; then
        git -C "$WEB" rebase --abort >/dev/null 2>&1 || :
        git -C "$WEB" reset -q --hard HEAD || :
      fi
      exit "$rc"
    ' 0
    if [ ! -f "$R/phase-synthetic464/run_manifest.json" ]; then
      echo "WAITING_FOR_SYNTHETIC_V6_SOURCE"; exit 0
    fi
    git -C "$WEB" fetch -q origin main
    git -C "$WEB" reset -q --hard origin/main
    now=$(date -u +%s)
    latest=$(git -C "$WEB" log -1 --format=%ct)
    if [ $((now-latest)) -lt 240 ]; then
      echo "NEUTRAL_PAGES_QUIET_WINDOW $(date -u +%FT%TZ)"; exit 0
    fi
    if [ ! -f "$WEB/site/bench/data/runs.json" ] ||
       [ ! -f "$WEB/site/bench/data/assembler-evidence.json" ]; then
      echo "NEUTRAL_SITE_CONTENT_NOT_DEPLOYED"; exit 3
    fi

    # Optional new PX receipts are routed to the neutral evidence publisher,
    # never to the retired exploratory-candidates snapshot.
    if [ -n "${PX_RESULTS:-}" ]; then
      PYTHONPATH="$REPO:$REPO/benchmarks" "$PY" -m \
        benchmarks.assembler_bench.exploratory_publication \
        --site "$WEB/site/bench" \
        $(for spec in $PX_RESULTS; do printf '%s' "--results $spec "; done) \
        --publish-neutral
    fi

    # A fresh read-only actual-ID inventory each cycle: as soon as a new image
    # is verified in the pinned store, its receipt and local ID are available
    # to the neutral publisher. An unavailable inventory never blocks an
    # ordinary publication of already verified measurements.
    PX_IDENTITY_ARGS=""
    PX_IDENTITY_FLAG=""
    IDENTITY_INVENTORY="$R/comparator-services/px-identity-inventory.json"
    if [ -f "$PX_STORAGE_CONF" ] && [ -f "$PX_REGISTRY" ] &&
       [ -d "$PX_ROOT/receipts" ]; then
      if PYTHONPATH="$REPO:$REPO/benchmarks" "$PY" -m \
           benchmarks.assembler_bench.px_identity_inventory \
           --registry "$PX_REGISTRY" --storage-conf "$PX_STORAGE_CONF" \
           --receipts "$PX_ROOT/receipts" --output "$IDENTITY_INVENTORY"; then
        PX_IDENTITY_ARGS="--identity-preflight $IDENTITY_INVENTORY --identity-receipts $PX_ROOT/receipts"
        PX_IDENTITY_FLAG="--px-identity-inventory $IDENTITY_INVENTORY"
      else
        echo "PX_IDENTITY_INVENTORY_UNAVAILABLE $(date -u +%FT%TZ)"
      fi
    fi

    # Ingest newly immutable PX cohort case receipts (score, diagnostics,
    # failures, peak RAM) before republishing; read-only on PX state.
    if [ -f "$PX_ROOT/receipts/index.json" ]; then
      PYTHONPATH="$REPO:$REPO/benchmarks" "$PY" -m \
        benchmarks.assembler_bench.px_cohort_ingest \
        --site "$WEB/site/bench" --root "$PX_ROOT" \
        --real-data "$REAL_DATA" --registry "$PX_REGISTRY" \
        --handoff-dir "$PX_ROOT/handoff" $PX_IDENTITY_ARGS
    fi

    PYTHONPATH="$REPO:$REPO/benchmarks" "$PY" -m \
      benchmarks.assembler_bench.current_publish \
      --site "$WEB/site/bench" \
      --synthetic "$R/phase-synthetic464" \
      --synthetic-data /workspace/ivanka-synthetic-abundance15-464-20261117 \
      --synthetic-runner "$SYN_SOURCE" $PX_IDENTITY_FLAG \
      --real "$R/phase-real198" --real-data /workspace/denovo-example-io-1 \
      --runner "$R/comparators-real-source" \
      --attestation "$R/minimal-images-attestation-v2.json" \
      --images "$R/minimal-images.json" \
      --physical-witness "$R/physical-input-pairs-witness.json" \
      --physical-attestation "$R/physical198-input-attestation.json" \
      --resources "$R/phase-resources" \
      --real-retries "$R/phase-real198-memory-retries" \
      --exact-real "$R/exact-sidecar-v6-20261120" \
      --exact-synthetic "$R/exact-sidecar-v6-20261120" \
      --with-activity --cohort-order real,synthetic --migrate

    # Fold immutable canonical remap receipts into the public report AFTER
    # current_publish, so the ordinary publisher cannot overwrite them. The
    # receipt root is read-only; a coordinator must supply the exact registry.
    if [ -n "$REMAP_PUBLICATION_REGISTRY" ] &&
       [ -d "$PX_ROOT/remap/receipts" ]; then
      if ! PYTHONPATH="$REPO:$REPO/benchmarks" "$PY" -m \
           benchmarks.assembler_bench.remap_cohort_publication \
           --site "$WEB/site/bench" --root "$PX_ROOT" \
           --registry "$REMAP_PUBLICATION_REGISTRY"; then
        # An optional receipt publication must not stop ordinary measured
        # data or the image-identity import; the stderr trace remains in the log.
        echo "REMAP_PUBLICATION_UNAVAILABLE $(date -u +%FT%TZ)"
      fi
    fi

    # Source-attested resource evidence, scrubbed at the publication boundary.
    if [ "$(git -C "$Q" rev-parse HEAD)" = \
           f06da0e6fb151f092c8f0b8d9d70615a0cd2d0e3 ] &&
       [ -z "$(git -C "$Q" status --porcelain)" ]; then
      PYTHONPATH="$Q:$Q/benchmarks" "$PY" -m \
        benchmarks.resource_limits.report_cli --root "$R" \
        --output "$WEB/site/bench/data/resource-policy.json"
      PYTHONPATH="$REPO:$REPO/benchmarks" "$PY" -m \
        benchmarks.assembler_bench.resource_policy_neutral \
        --path "$WEB/site/bench/data/resource-policy.json"
    else
      echo "RESOURCE_POLICY_SOURCE_DRIFT"; exit 3
    fi

    # A fresh directory each cycle: site_build refuses to overwrite a build.
    VERIFY_ROOT=$(mktemp -d "$R/neutral-verify-root.XXXXXX")
    VERIFY="$VERIFY_ROOT/site"
    if ! PYTHONPATH="$REPO:$REPO/benchmarks" "$PY" -m \
        benchmarks.assembler_bench.site_build --output "$VERIFY"; then
      rm -rf "$VERIFY_ROOT"
      echo "NEUTRAL_SITE_VERIFY_FAILED"; exit 3
    fi
    rm -rf "$VERIFY_ROOT"
    PYTHONPATH="$REPO:$REPO/benchmarks" "$PY" -m \
      benchmarks.assembler_bench.public_vocabulary --site "$WEB/site/bench" || \
      { echo "NEUTRAL_VOCABULARY_FAILED"; exit 3; }

    git -C "$WEB" add site/bench/data/runs.json \
      site/bench/data/mapping-diagnostics.json \
      site/bench/data/live-fork-attestation.json \
      site/bench/data/resource-policy.json \
      site/bench/data/assembler-evidence.json \
      site/bench/data/container-image-ids.json
    if ! git -C "$WEB" diff --cached --quiet; then
      # The automated publisher is the actual contributor; Otto is the signer.
      git -C "$WEB" -c user.name="Otto Jung" -c user.email="otto.jung@vauplace.com" \
        commit -S -qm "Publish neutral cohort-owned Assembler Bench results" \
        -m "Co-authored-by: Ivanka Benchmark Publisher <ivanka-bench-publisher@marceline-dev>"
      verify-otto-commit --repo "$WEB" HEAD
      if ! git -C "$WEB" push -q origin HEAD:refs/heads/main; then
        # Another publisher may have advanced main; rebase our data-only
        # commit and retry rather than dropping verified measurements.
        git -C "$WEB" fetch -q origin main
        git -C "$WEB" -c user.name="Otto Jung" -c user.email="otto.jung@vauplace.com" \
          rebase --gpg-sign origin/main
        verify-otto-commit --repo "$WEB" HEAD
        git -C "$WEB" push -q origin HEAD:refs/heads/main
      fi
      echo "NEUTRAL_SITE_PUSHED $(date -u +%FT%TZ)"
    else
      echo "NEUTRAL_SITE_UNCHANGED $(date -u +%FT%TZ)"
    fi
  ) 9>"$R/comparator-services/neutral-publisher.lock" >>"$LOG" 2>&1
  rc=$?
  set -e
  if [ "$rc" -ne 0 ]; then
    echo "NEUTRAL_PUBLICATION_RETRY rc=$rc $(date -u +%FT%TZ)" >>"$LOG"
  fi
  sleep 300
done
