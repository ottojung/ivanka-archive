# INTEGRATED VARIANT (review-only, NOT executed, NOT approved)

This tree is an integration staging of the approved Unicycler cutover
`95f072cf` on top of the separately approved SAVAGE exit-race guard cutover
`8eeba008` (live base `b8720600`), plus the PR613 priority-tier merge
`f46729f4` supervisor. Neither cutover is reverted: all SAVAGE guard modules,
its 20-source identity manifest `8d53ab75...` and its exit-race tests remain
byte-identical to `8eeba008`; only the Unicycler source pins and the PR613
`balanced_pending()` priority ordering are added.

Integrated absolute pins (sha256):
- `px_execution.py` `2e9aff6c3a03cc65067b62f7663f805ba4f6747e343a8b5b8bf4de92bf73cba8` (unchanged from 95f072cf)
- `px_supervisor.py` `85e3538edf055d130555e9a0bebea039f916fa68f4cedb1491d53c4b02726998` (PR613 priority)
- `px_control_identity.json` `7f5ddd43cafd0d407001c9526585f8b4726cbafec1bd25d0f25bcf4ba8ca4d04` (identity now pins the priority supervisor)
- `px_guard_source.py` canonical `aac75a7426b83583613c1b3344b9bd693f6d9003e7139a6c89d012253321226a` and declared `CONTROL_GUARD_SOURCE_SHA256` equal; `CONTROL_IDENTITY_SHA256` equals the integrated identity above.
- SAVAGE guard cutover pins retained: `proc.py 4abd9672...`, `tree.py ca20565b...`, `build.py c7dfaeb3...`, identity manifest `8d53ab75...`.

Verification at staging: 109 focused tests pass (cutover, execution, supervisor priority, guard source, SAVAGE exit-race); preflight `ok=true` with fresh dynamic counters (never hardcoded). This integration requires fresh independent review (5Uep) before any deployment. The tables below describe the original single-cutover variant and are retained as provenance.

---

# Prospective PX image-binding control cutover (source-only, NOT executed)

Reviewed PR608 source: `ottojung/ivanka` branch
`agent/1g3L8XZ2-px-image-resolution-binding-20261128` @
`7610a2c50913d8313f2763ed2e682c03c3e4fed9` (rebased on current main; hosted
CI all green).

Prospective cutover branch (this tree, on EXACT live control base
`b8720600c9f10e71472b2b55210badeabc257a81`):
`agent/1g3L8XZ2-px-image-cutover-20261128`. The authoritative immutable source
identity is the exact file-hash table below, not a mutable branch head; confirm
the current reviewed head with `git ls-remote` at cutover time.

Live control at preflight: `/workspace/ivanka-px-control-cutover` HEAD
`b8720600c9f10e71472b2b55210badeabc257a81`. No live file was changed.

## Exact immutable cutover files (sha256)

| path | live/base bytes | reviewed prospective bytes |
|---|---|---|
| `benchmarks/assembler_bench/px_execution.py` | `aafaa2f1f68709d83226f5f0f9c02c36e13e038938289917e62925ff25c54d58` | `2e9aff6c3a03cc65067b62f7663f805ba4f6747e343a8b5b8bf4de92bf73cba8` |
| `benchmarks/assembler_bench/px_control_identity.json` | `8891c6520f9aaa652ce0f9bde800513333ebdc0f57f4986777ad9fc4189d0286` | `115bc8b698b3397bc70d1f2141661722d16e39bea200a17df9b5e515a21bd8c3` |
| `benchmarks/assembler_bench/px_guard_source.py` | `073760e54137acd6cbbe913c4a6cfa8ad2c59d12285ca9380023a7deec670d69` | `15ae19fffd76b6a0fcb5f12656d9d251c2729448167a3068470607e2d4335281` |

Other pins carried in the prospective `px_guard_source.py`:
`CONTROL_IDENTITY_SHA256 = 115bc8b6...`; canonicalized
`CONTROL_GUARD_SOURCE_SHA256 = a9528e4f3275f1b03d5cbf7d62de061d4fb5f70e928d03c87438c9ade4c1458a`.
`px_image_cutover_preflight.py` sha256
`6cec3c21efd1e36e8843e9c2ef01550ad354defb11182a875e5d5279dc520619`;
`px_image_cutover.py` sha256
`3592c5a514f7282ceb8702c46f11027156032a7ec3a69bae9ded7f1983aafde9`;
`test_px_image_cutover.py` sha256
`3cf90fa7e76e73601def07a11826bee66d2aa9773cce41e1db284fd1566e9535`.

The preflight fails closed automatically unless the live control still has base
HEAD and exact base bytes (`aafaa2f1...`, `8891c652...`, `073760e5...`), the
prospective `px_execution.py` matches the prospective identity manifest, the
declared identity and canonicalized guard-source pins agree, the pinned
`storage.conf` is exactly `driver=overlay`,
`graphroot=/workspace/ivanka-exploratory-podman-20261121/store`,
`runroot=/workspace/ivanka-exploratory-podman-20261121/run`, and all nine
images resolve uniquely.

## Preflight (already run read-only, exit 0)
`PYTHONPATH=benchmarks python3 -m assembler_bench.px_image_cutover_preflight`
from this prospective tree: live HEAD matches base; prospective identity and
guard-source constants match their declared hashes; all nine pilot images
resolve in the pinned store. Unicycler manifest `7eded278...` maps to local ID
`bec004a8d0e134a06c39d45ee17d38dd53d1e536783ae61e80242143501c2a9a`; the
other eight IDs pass through unchanged. Regression suites: 114 tests pass
(px_execution, px_guard_source, px_cohort_scheduler, exploratory_policy,
startup identity); ruff/diff-check clean.

## Registry promotion and checkpoint reconciliation (part of the named cutover)
The active registry
`/workspace/ivanka-exploratory-ten-20261121/private-frozen-ten-pilot-registry-20gib-20261124.json`
still has `unicycler` `status=source-pinned`, `image_sha256=null`
(sha256 `248f489e...`). The coordinator-staged registry
`...private-frozen-ten-pilot-registry-20gib-unicycler-canonical-20261128.json`
(sha256 `4fefa3a6...`) carries `image_sha256 7eded278...` plus image and pilot
evidence bindings. The registry row deliberately keeps the **immutable manifest
digest** `7eded278...` because `exploratory_policy.verified_receipt` requires
candidate `image_sha256 == image receipt image_sha256`; rewriting the registry
to the local ID would fail source-bound evidence verification. The R001 runtime
defect is fixed at argv construction: `px_execution.micall_argv` now resolves
that manifest digest through the pinned store inventory to the **bare local ID**
`bec004a8d0e134a06c39d45ee17d38dd53d1e536783ae61e80242143501c2a9a`, which is
what `podman run --pull=never` receives. No registry or receipt identity is
rewritten. `benchmarks/assembler_bench/px_image_cutover.py` provides
fail-closed, source-only helpers: `registry_promotion_plan` proves only the
`unicycler` row changes and the digest/evidence identity is exact;
`apply_registry_promotion` backs up the active registry and atomically installs
the staged bytes; `reconcile_checkpoint` rebinds
`state/checkpoint.json` from the freshly verified pre-promotion plan digest to
the freshly computed promoted plan digest, while carrying forward the SAME
completed receipt IDs. Pending/accepted counts
and completed IDs are DYNAMIC and must be re-read from the fresh snapshot at the
actual drained boundary; the preflight reports them but never hardcodes them.
Before rebinding, the old checkpoint plan digest is asserted against the
pre-promotion ACTIVE registry plan; a stale checkpoint fails closed. No receipt,
attempt index, frozen file or qualification state is reset or edited. Promotion,
backup and restore use same-directory temp files, fsync and `os.replace`, never
truncate-in-place; restore also fails closed on backup digest drift. The preflight now
fails closed unless the promotion is exactly one row, the staged hash is
`4fefa3a6...`, and every completed receipt ID is still known under the promoted
plan. A new R001 attempt binding must be separately authorized; the original
`binding_unavailable` receipt stays unchanged.

## Authorized cutover (only after coordinator/scheduler owner approval)
1. Re-verify live HEAD `b8720600` and the three base hashes above; require a
   named boundary, zero active leases, drained/downed supervisor and exact
   runtime attestation. Never copy into a running control.
2. Copy exactly the three prospective source files from this immutable tree
   into `/workspace/ivanka-px-control-cutover`; do not touch any other source,
   receipt, image store, frozen data, roster or site file.
3. Back up and atomically promote the staged registry, then back up and rebind
   the derived checkpoint with the unchanged completed receipt IDs (helpers
   above). Verify exact backup/installed hashes.
4. Re-run the preflight and the regression suites; require exit 0 and
   `px_guard_source.verify()` success on the new pins.
5. Only then permit supervisor admission and one fresh R001 retry classified
   `binding_unavailable`, using a NEW attempt binding and coordinator-selected
   frozen inputs. Never rerun or rewrite an unchanged successful case.

## Rollback
Under the same named approval, restore in reverse order using exact backups:
1. Restore the active registry from its promotion backup and the checkpoint
   from its reconciliation backup (`px_image_cutover.restore_from_backup`).
2. Restore the three source paths from immutable base commit `b8720600` with the
   base hashes above (`git -C /workspace/ivanka-px-control-cutover checkout
   b8720600 -- <three paths>`).
3. Re-verify base hashes, old plan digest, `px_guard_source.verify()` and the
   regression suites; confirm original receipt files are byte-identical. No
   published git history is rewritten; the reviewed PR608 and prospective
   cutover branches remain intact for re-review.
