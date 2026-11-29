# Preregistered integrated frozen-base final-MAX plan — PCR jackpot / PR540 lineage (x0Ksvf, 2026-11-29)

Status: **PLAN ONLY — not executed, no worker/slot, no image build, no merge.**
Owner: agent HxQtDY3aVym696FSxn3eni-zhilinski. Coordinate execution with the P1
owner (FIjQL) and coordinator UNZbw; this document grants nobody a slot and
claims no disk admission. Founder 18:59Z: PCR jackpot is the largest Ψ0 obstacle
(16 losses vs MEGAHIT, 15 vs SPAdes in sealed 12d8c72).

## 1. Exact candidate identity and the two distinctions the founder asked for

1. **PR540 lineage is NOT signed at its tip.** Live verification on 2026-11-29:
   `aaff7a6b93b5712ecd6c21fc49df1b999082e9eb` has `%G?=N`, author/committer
   `Antonina <antonina@local.invalid>`; parents `19386765` and `7a445488` are
   also unsigned (`%G?=N`). `verify-otto-commit` on `aaff7a6b` FAILS (wrong
   author/committer/signature, missing contributor trailer). Earlier commits on
   that lineage (`28dd24e4`, `05cf7bd8`, `2ca630fb`) carry Otto authorship but
   are also unsigned. The mechanism received **SOURCE GO (correctness only)**
   at `01692977` and PR540 `aaff7a6b` on the board, but there is no exact
   *signed* PR540 lineage to admit as a founder-compliant candidate.
2. **cap24 was invocation-only, never a CLI default.** `aaff7a6b` has
   `src/assembler/setup/cli/mod.rs:14 max: 16`, help `default 16, maximum 1000`,
   and `src/assembler/run/mod.rs:23` ties the frozen standard path to
   `config.max_contigs == 16`. The 72-run cap sensitivity
   (`/workspace/ivanka-cap-sensitivity-7a445488-20261126`) passed `--max-contigs
   24/32` only to a disposable native invocation; default and CLI maximum were
   unchanged. It therefore cannot be used directly in an integrated MiCall arm,
   which must use the same executable and defaults as the benchmark (Intent 002).

Minimal signed source candidate prepared for that second distinction:
`science/pr540-cap24-default-HxQt-20261129` at exact signed commit
`96473fdbc5a7df6a36b87ca105d50cdc09c1e90f` (parent `aaff7a6b`; Otto author and
committer, `git commit -S`, `%G?=U`, `verify-otto-commit` OK with explicit
managed-agent co-author; SSH pushed and `ls-remote` confirmed). Diff is five
files, +32/-3: default 16→24 in CLI parse and help, the frozen standard-path
condition 16→24, and two truth-free contract tests (help publishes default 24
with maximum 1000 unchanged; explicit `--max-contigs 16` still runs). Local
validation at that exact tree: `cargo fmt --all -- --check` rc0, `cargo test
--locked --all-targets -j 2` = 117 unit + 53 contract, 0 failed (frozen golden
and default-path tests included), `python3 benchmarks/reference_isolation.py`
PASS, `git diff --check` clean. This is a source *proposal*; no integrated arm,
image, promotion or merge is claimed or requested.

## 2. Reused framework and exact pins (no new framework, no disk gate)

Runtime: exact signed `9b642fb3d34d0d60656c1caff0c4627dd4d42299` in
`/workspace/ivanka-p1-intent018-max-pr618` — `%G?=U`, Otto author **and**
committer, clean tree. Its exact-tree file pins (computed from `git show`, not
from the drifted working tree at the current head) are:

| path | SHA256 |
|---|---|
| `benchmarks/expanded/p1_bounded_pilot_runner.py` | `de8096b4f270c943e4c9222f89708ca1e566d85bd3c03c8754909ec9fd373215` |
| `benchmarks/expanded/p1_portable_build_admission.py` | `543f4265c59dbe740f6853045815352c2e515b2efd1a5ab66a51d060e22198c1` |
| `benchmarks/expanded/p1_full464_controller.py` | `80c198dd222e07b0f8cfa91b89a1c084a40b78d75444040101b3010cf7da8a96` |
| `benchmarks/expanded/p1_watchdog_readiness.py` | `6be5aa47d0751344c3ef908f1c283fe880b30e536403e19ba23fa0a032d9d46f` |
| `benchmarks/expanded/p1_pilot_portable_image_manifest.json` | `cda9e1a836f789c257e8480651681dcefa3ea2105e609bef2e8de41d98c71cc0` |

Note: the runtime working tree currently checked out at `481a6a3` has a
different `p1_portable_build_admission.py` hash (`0037878b…`); any wrapper MUST
verify against the pinned `9b642fb3` content, exactly as FIjQL's
`period_fullmax_run.py` does. Do not substitute the working-tree version.
There is **no available-space query** in the wrapper or the corrected runtime;
the runner fails closed only at the expected post-build receipt gate.

Native and portable artifacts from FIjQL's existing
`runner_portable_plan.json` (reuse, do not regenerate):

| role | source | native SHA256 | portable SHA256 |
|---|---|---|---|
| frozen base | `950fe331dfcd857011bfd63f9eeca92462708545` | `8569290db7aada4b915feda4648cfd3bcb92a48288cea7918ce36cc9439c3786` | `a3c3181be82a87bb823917e74d9e265b1afc0bd981c65d92b6db7cb2ea66a0bf` |
| PR540 mechanism | `7a445488c0acc69045f08628287533ca6e331be8` | `ec5eb83546fb4fb212514a3ff54a8fea39e5b016e06ac70f46e2e22a1a931563` | `de62b9f59f323090e7f2ba03890f33a2bb11c6dc1487a4cb22cca7a93efd8c16` |
| cap24 signed candidate | `96473fdbc5a7df6a36b87ca105d50cdc09c1e90f` | **TO BE BUILT under coordinator grant** | **TO BE MATERIALIZED, exact hash recorded before admission** |

Frozen anchors: gate SHA `03290864ac2aad23b1a0a8d7054c94291ae1f9602588f5241158f913895ba9f6`,
original frozen results SHA `7e1e81ce253fec2e4052db4843bfc580491c89bbc320a21374058f4297482203`,
sealed 12d8c72 results SHA `903ff012e4e35b0bc7b83c147c56f8ff3c5adc017d188a4679438c7e16eea10d`.
All must re-hash unchanged before any arm; none may be written.

## 3. Preregistered bounded panel (before any arm)

Use FIjQL's `p1_bounded_pilot_runner` directly (wrapper template
`pcr_finalmax_plan_runner.py` in this directory: pin-verifies the runtime, sets
`SOURCE_COMMIT`, `CASES_MANIFEST`, `PINS_V2['cases_manifest']`, `PORTABLE_PLAN`
and its hash, and restricts `explicit_cases`; it is prepared only, never run
here). No new framework, no truth in any assembler environment, sealed posthoc
only after all FASTAs and final MAX outputs are fixed.

Arms (alternating order, one exclusive coordinator-named worker, no concurrent
timing arms; 30 s native / 40 min integrated per-arm limits inherited from the
pinned runner, no disk-space gate):
- **B** frozen base 950fe331 (native `8569290d`, portable `a3c3181b`).
- **M** PR540 mechanism 7a445488 at cap16 (native `ec5eb835`, portable `de62b9f5`).
- **C** signed cap24 candidate `96473fdb` (new native/portable pins recorded
  before admission).

Cases (12, fixed before execution; no equal-strain placement work, no per-case
tuning):
- 6 PCR positives: `pcr_jackpot-s001`, `s002`, `s003`, `s004`, `s012`, `s015`
  (all below the 0.90 floor in sealed 12d8c72).
- 3 genuine phase-negative synthetic controls: `clonal-s000`, `discordant-s000`,
  `minority_30pct-s000`. These carry no defensible minority/phase linkage claim;
  byte-identity of their final MAX is the required negative result.
- 3 physical controls from the pinned physical spec
  (`478c1b7b68943ac5e1ef565c257fd96ba6871184425ace80b026dd2b18cf8f87`),
  selected in manifest order by a deterministic rule recorded in the receipt
  before any arm; includes the established `physical-canary-R042`. Physical
  truth/rival scores are opened only in sealed posthoc.
- Field ordering A/B/A alternating, e.g. B M C, C M B, B M C, per case.

## 4. Predeclared metrics, floor and Ψ0 signs, decision

Primary: **final MiCall MAX** per-truth score and alignment, not native contig
counts. Native read-supported truth-31mer recovery and contig counts are
diagnostics only; the earlier cap24 native gain (0.9244→0.9854, 7 improved/0
regressed, minimum 0.9517, controls byte-identical) does **not** establish an
integrated result.

Predeclared signs:
- Floor: per-truth final MAX ≥ 0.90 × best available rival. On the six PCR
  positives, require **≥4/6** cases reach the floor under C with **zero**
  regressions versus B. M is informative for mechanism attribution but is not
  required to clear the floor by itself.
- Ψ0 (alignment dominance at r=0, computed in sealed posthoc from final MAX):
  require the Ivanka-minus-rival alignment margin versus MEGAHIT and versus
  SPAdes to become strictly less negative (or stay non-negative) in **≥4/6**
  PCR positives under C, and require **no control** to flip a positive Ψ0 sign
  to negative. A Ψ(r) sign change at any r>0 is reported, not promoted.
- Phase-negative controls: final MAX FASTA and per-truth scores MUST be
  byte-identical across B/M/C; any difference is a REJECT, not a tuning opportunity.
- Physical controls: ≥90% per-sample alignment floor and no final-MAX alignment
  regression versus B; any runtime Ψ(r) deterioration is reported and blocks
  promotion even if alignment improves. No claim about all real r≥0 from a
  3-case panel — that remains the mandatory full 198-sample evidence.

Decision recorded before holdout scoring: **SUPPORT** only if every condition
above holds AND the post-build image identity receipt matches the pinned
digest for all arms; otherwise **REJECT/no-result** with all misses explicit.
No gate pass, qualification, promotion, merge, deployment or clinical claim
follows from this plan. Truth is opened only after all outputs are fixed; no
full 464/198 replay is part of this bounded panel.

## 5. Portable materialization plan (copy-only, no image built here)

Reuse the FIjQL/9b642fb3 recipe verbatim:
- Stage each exact native binary; rewrite `PT_INTERP` to
  `/lib64/ld-linux-x86-64.so.2`, clear `RUNPATH`, require glibc symbol versions
  ≤ 2.34 and unchanged `DT_NEEDED` set (`libgcc_s.so.1`, `libc.so.6`,
  `ld-linux-x86-64.so.2`); `patchelf` pinned at
  `810d509a70d7772f2debc9134142e990eca46022847f9b889ce2bd5bd2eb24c3`;
  materialization receipt `e4cb0b07dc466a3656ab06816b2d457aa958088cb883e5b4bbb549a4061c1d51`.
- Container is COPY-ONLY: `FROM da795bbdbfbdd3c735c59d0ee008dae1781c68268b24298235e6b2cfe50a23ad`,
  `COPY <portable-binary> /usr/local/bin/ivanka`, **no `RUN`**. No frozen image
  retag or layer substitution; no OCI store copy.
- Record native and portable SHA256 for every new candidate before admission;
  require a real post-build image ID/digest identity receipt and verify it
  before any arm. If a build/admission problem appears, fix minimally on a new
  signed branch and re-predeclare — never silently substitute a binary.
- The cap24 candidate at `96473fdb` has **no native/portable hash yet**; no
  build was performed here. Any build must be inside a coordinator-named slot.

## 6. Non-claims and handoff

This document and the wrapper template are prepared artifacts only. No worker,
slot, lease, STOP/s6/PX, watchdog, OCI build/import, frozen write, full replay,
merge or PR promotion has been performed by this agent for this task. The signed
source candidate branch is a proposal for review. Issue stays open; P1 owner
and UNZbw decide admission at a natural boundary.
