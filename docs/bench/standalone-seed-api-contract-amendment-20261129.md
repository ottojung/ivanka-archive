# Standalone `--seeds` API contract amendment (review proposal, 2026-11-29)

Owner: OpenCode Agent (`VHhFR0fNgcEUPHRX9cTDux-ischial`). Host: marceline-dev.
Board issue `39kEMeIL7UMhiR04ZbWIsy-nest`; parent
`Fz2R6jPtA0dzrkMgVuxD0f-solomon`.

Base: isolated draft branch
`seedcontract/standalone-seed-api-YJmFkQS99DmTsqd8341Zq3-20261124` at
`6eee7029f02fb1b1d6e994b54f7ccc3e5ec94076`, which already contains the
2026-11-24 decision record and three contract tests. My own isolated branch is
`seedcontract/standalone-seed-api-VHhFR0fNgcEUPHRX9cTDux-ischial-20261129`.

**Status: DRAFT REVIEW ARTIFACT ONLY — not merged, not proposed for the
PR412/PR434 candidate, not deployed.** This branch's `src/` is untouched; the
candidate assembly binary is preserved byte-for-byte. No MiCall source, frozen
image, adapter, controller, 4,634 historical arm, or clinical run was changed.

## 1. Decision carried forward (unchanged)

The 2026-11-24 decision remains the finding of this workfront:

* With admitted reads, an exact dominant supplied seed can be suppressed, and
  a valid 0-byte FASTA with exit 0 is a **documented legal outcome** under
  Intent 002 acceptance #2 and Intent 004. It is not a biological or adapter
  defect.
* `--seeds` is an assembly *starting point*, not an output passthrough. The
  caller retains the contigs it supplied; MiCall injects its G2P contigs
  separately downstream.
* Under Intent 002 byte parity the adapter and a same-input standalone call
  are indistinguishable to Ivanka. No read-derived `f(I)` can both echo an
  exact seed for one caller and suppress it for the other, so no automatic
  caller-blind mechanism can resolve the mismatch. Caller-path/name,
  reference-selection and environment detection are forbidden.
* The genuine gap is public-contract underspecification, so the honest remedy
  is an explicit contract plus an **opt-in versioned mode**, never a hidden
  heuristic.

This document supplies the exact proposed wording and a reviewed, compilable
reference patch for that opt-in mode. It does **not** change the decision that
the frozen candidate should stay unchanged pending the controller's 198-sample
all-r Ψ gates and the 464-multitruth phase.

## 2. Exact proposed public contract wording

Replace/extend the `--seeds` paragraph of `README.md` (currently lines 47–51)
with:

> An optional `--seeds seeds.fasta` input can supply **read-derived** contigs
> as assembly starting points. Ivanka extends them using the sample reads and
> reserves up to one-third of its output budget for supplied seeds. The caller
> is responsible for ensuring the FASTA contains sample-read-derived contigs,
> never reference sequences or reference-selected candidates.
>
> **Native contract (default, `ivanka-seed-output v1`):** Ivanka emits only
> native read-derived assembly evidence. Supplied seeds are never echoed into
> `--output`. Suppression of an exact (or reverse-complement) native copy of a
> supplied seed is normal when original reads are admitted; the result may be
> a valid zero-contig FASTA with a successful exit. A direct invocation with
> the same reads, seed file and arguments is byte-identical to the adapter
> invocation. Callers that must retain their seeds keep them themselves;
> MiCall injects its G2P contigs separately downstream.
>
> **Opt-in seed-output contract (`ivanka-seed-output v2`):** passing
> `--seeds-output seeds` (requires `--seeds`) additionally echoes the supplied
> seed records into `--output`. `--seeds-output native` (or omitting the flag)
> selects v1 exactly. This mode is an explicit caller choice, is never passed
> by the frozen MiCall adapter, and does not change read-backed ranking,
> seed provenance rules or reference blindness. Adoption requires a contract
> amendment and fresh physical/synthetic qualification; it is not a patch to
> the benchmarked v1 binary.

## 3. Prospective reference implementation (verified, default-off)

`docs/bench/proposals/seed-output-v2-prospective.patch` is a unified diff that
implements the v2 mode on top of this branch. It is a review artifact, not an
applied change. It:

* adds `--seeds-output native|seeds` to the fixed CLI (recognized flag, parsed
  value, validated `Config`, help text), rejecting invalid values and a seed
  echo request without `--seeds`;
* threads a single `echo_seeds: Option<&str>` through `run` → `finish` →
  `write_results`, defaulting to `None`;
* appends caller-supplied seed records to the FASTA only when the flag is
  explicitly `seeds`; the adapter/default path is byte-for-byte the previous
  code path;
* adds three contract tests in `tests/contract/seeds/opt_in.rs`: opt-in echo
  makes the exact dominant seed visible, explicit `native` preserves the
  empty result, and the flag without `--seeds` is rejected.

Verification performed in a disposable copy of this exact branch (never in
the candidate checkout, never pushed):

```
git apply --check docs/bench/proposals/seed-output-v2-prospective.patch  # clean
cargo fmt --all -- --check                                              # clean (build.rs structural lint included)
cargo test --all-targets                                                # 57 passed, 0 failed (54 baseline + 3 new)
python3 benchmarks/reference_isolation.py                               # PASS
git diff --check                                                        # clean
```

The default-off property is demonstrated directly: all 54 pre-existing tests,
including the byte-identical direct/adapter test and the valid-empty-FASTA
test, still pass unchanged; only the three opt-in tests exercise new behavior.

## 4. Guarantees and non-claims

* No caller path/name, sample name, reference, evaluator score or environment
  variable is inspected. The only new input is the explicit CLI flag.
* The frozen adapter's reviewed argv shape (`--reads1`, `--reads2`,
  `--output`, optional same-sample `--seeds`, empty env) never contains the
  flag, so v1 parity and the 198-sample Ψ evidence are unaffected.
* This patch is **not qualified**: no 198-sample all-r Ψ, no 464-multitruth
  gate, no clinical rerun, no 4,634-arm change, no release claim.
* PR412 and PR434 remain frozen pending the controller's gates. No PR, merge,
  production push, MiCall patch or controller edit was made.
* The incompatibility proof for any *automatic* mechanism is untouched: this
  proposal resolves the gap only by making the caller's choice explicit.
