# Build-only snapshot exit-race guard pins (source proposal, 2026-11-29)

Scope: reviewed-source proposal only. No live guard deployment, no worker slot,
no STOP/lease/s6/supervisor/watchdog/registry/frozen change.

Two genuine guarded SAVAGE builds failed `measurement_unavailable`: first
during Python 2.7.18 `configure`, then at `make sharedmods` after the chroot
isolation correction. The launcher-tree sampler reads `/proc/<pid>/stat` and
`/proc/<pid>/status` independently. A short-lived compiler child can exit
between those reads, leaving a readable structural record with a null VmRSS.

## Deployed guard pins (control head `b8720600...`, unchanged)

| Module | SHA-256 |
|---|---|
| `benchmarks/fail_closed_guard/proc.py` | `2a3c1756af427bdd5945b66245a0e6d31b2f37d2cb3e287341833d016c322cae` |
| `benchmarks/fail_closed_guard/tree.py` | `92f07859cdd7c3539b8d32908501088f56715ae375d3fa84b1b721e76a99fe85` |
| `benchmarks/fail_closed_guard/build.py` | `edf6585f84f919db6d677e34a4597dc57e9dcc6d2d77ab06e81ee6c33c9c80dd` |
| `benchmarks/fail_closed_guard/watch.py` | `07356fc4b29e1e6bc5b11659048bc5437a70037a29dde197dd795540fd66da96` |
| `benchmarks/fail_closed_guard/identity.py` | `1feecc9e75e71c4bf54b2dbd960cc92886fa00cd9a564c7d220e90f4163aa973` |
| `benchmarks/assembler_bench/exploratory_runtime/monitor.py` | `b0bbefa221ff092acf33021b0203f2b07a912c250fc0893e8fdd59dad642293c` |
| `benchmarks/assembler_bench/exploratory_runtime/cli.py` | `9189cedd3eb6a4daf78daebc16d5ba6629b8d1466e92659b0b0df97c10afc21c` |

## Proposal pins

| Module | SHA-256 |
|---|---|
| `benchmarks/fail_closed_guard/proc.py` | `feddc40179fc5010417ab32cebe313d8767e671780637bf6824631e61faaf209` |
| `benchmarks/fail_closed_guard/tree.py` | `3a8aaac88be410b57e0e4e792da7717a8b222835f24ede7fd49dafbbdd695673` |
| `benchmarks/fail_closed_guard/build.py` | `c46aaf9f121ce9b2b72f9f59a8ce3348c8072de038f69f22993a7fcf0962ef9d` |
| `benchmarks/test_build_snapshot_exit_race.py` | `7e4796d662eff6667721ba4cfede88b93da2a12416f6f641d9f46e16b1ec1451` |

## Semantics

- `proc._record` reads `/proc/<pid>/stat` a second time only when VmRSS was
  unreadable, avoiding extra overhead for normal pilot snapshots. `exit_proven`
  is true only when both reads carry the exact same PID kernel `starttime` and
  the later state is `Z`, `X` or `x`.
- `build.rss` requires the bound launcher root to have a non-null RSS before
  summing descendants; the exited-child exception can never skip the root.
- Upstream main's proven-Z zero-RSS rule is preserved in the default path: a
  positively read `Z` contributes zero; live, unreadable or ambiguous states
  still fail closed.
- `tree.rss_bytes(..., allow_exited=True)` is the build-only addition. It
  additionally requires the same-PID starttime proof (`exit_proven`) and
  accepts final `Z/X/x`; a missing table entry or PID mismatch also fails
  closed. No positive RSS is fabricated.
- No RSS is ever replaced with zero. No resource threshold changes.

## Validation

- Reconciled against latest main `2d811954...`: upstream proven-Z zero-RSS,
  COPY teardown and watchdog improvements are retained; only the build-only
  exit-race proof and pins-doc/test are added.
- New focused suite: 13 tests OK, including root-RSS invariant tests and a
  bounded sequential spawn/reap reproduction of configure-style child churn
  (40 iterations, 10 snapshots each).
- Full guard/watchdog/fixture suite: 736 tests OK, including all
  `fail_closed_guard_*`, `fail_closed_watchdog`, watchdog contract/integration,
  COPY-overlay admission and `test_px_guard_source` CI fixture checks.
- `py_compile` and `git diff --check` clean.
