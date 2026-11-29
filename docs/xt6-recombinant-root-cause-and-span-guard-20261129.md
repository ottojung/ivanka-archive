# Xt6 P0: root cause of the error-free contradicted recombinant, and a span-boundary phase-negative control

Scope: Ivanka Rust assembler correctness only. Host `marceline-dev`. No MiCall
invocation, OCI build, frozen 198/464 data, IVA cache, original MiCall output,
PX/s6/STOP/lease/lock/shared-slot write, PR edit, merge or promotion. No
clinical or molecule-level phase claim. This document records an independent
re-derivation of an existing reviewed fix, a code-level causal diagnosis, and
one new adversarial regression control. It does not clear any integration gate.

## 1. Verdict

- Scoped source correctness for the reviewed candidate: **GO**, independently
  re-derived from a fresh clone and two freshly built binaries.
- New span-boundary phase-negative control: **GO** (both directions pass).
- Integration / merge: **NO-GO**. The remaining blockers are human/owner gates,
  not missing source work (see section 7).

## 2. Reproduction (pin-exact, reads-only)

Generator inputs, reproduced in an isolated clone of
`research/parallel-phase-veto-20261126` (`8a4630eb`):

```
python3 benchmarks/synthetic_phase_pairs.py \
  --length 1400 --read-length 100 --fragment-length 300 \
  --pairs-per-haplotype 1000 --variants 280 480 \
  --seed 39 --error-rate 0 FIXTURE_DIR
```

Re-derived fixture hashes (match the board pins exactly):

| artifact | SHA-256 |
|---|---|
| `synthetic_R1.fastq.gz` | `766f1024b8abefa71d30f5c9d744ebf3873cfe355fefcb40dfe3d44ce562315e` |
| `synthetic_R2.fastq.gz` | `3c566cfe0cf17d17c2f816c60a9eec4e1bcf8b0e3404ea1014023166505dd868` |
| `truth.json` | `77416396e947a446f08e562188049401c511e27024cd95ba6c7bb502a6643cdd` |

Both binaries were built locally with `CARGO_INCREMENTAL=0` and
`--locked --release` in separate `CARGO_TARGET_DIR`s; neither the preserved
staged binary nor the guard-overlay binary was invoked.

| arm | source commit | binary SHA-256 |
|---|---|---|
| stock (pre-veto parent of `af3a5f6`) | `7dbdbaefb1155f634a760034287cc9d480099bf9` | `bbc7aa888ea0398c4eeca54c21d6c8f21857caaf908dd981e447f992b45fe46b` |
| candidate | `8a4630eb208d75f2bd2eecb72ed555c891a6b1c5` | `f7afd7567d995edcb476c89c63c3fa5f51c83e87397b7f714a489036c5f3d5be` |

Assembler invocation (no truth, reference, panel or score reaches the binary):

```
BIN --reads1 synthetic_R1.fastq.gz --reads2 synthetic_R2.fastq.gz \
    --max-pairs 2000 --max-contigs {16,100} --output out.fa
```

| arm | `contigs.fasta` SHA-256 | fidelity verdict |
|---|---|---|
| stock, cap16 = cap100 | `3f6a2589a631a0bc5230a554aa2d3488c91a0b800050e7a540c267ea5f32dec1` | one 1398 nt contig, allele pair `G/T`, `unsupported_recombinant` |
| candidate, cap16 = cap100 | `e4836b00f83c757a8d6f236528e96de39f606afcee5fe5d40d56a6b6212b6d04` | one 1398 nt contig, allele pair `G/G`, `consistent_with_source_phase` |

The generating haplotypes are `G/G` and `T/T`; `G/T` occurs in neither.
`benchmarks/synthetic_phase_fidelity.py` reports 168 original read pairs
directly observing both variants. Candidate stderr contains exactly five guard
lines: four `withheld unsupported recombinant candidate (1398 nt, support …)`
and one `filtered 4 candidate(s) contradicted by direct original-pair evidence`
— withhold-only, no sequence mutation, no asserted phase. This reproduces the
reported failure and its correction with zero sequencing errors, so the defect
is not a Phred/noise artifact.

## 3. Causal mechanism in the Rust assembler

This diagnosis is about where the unsupported combination is *created*; the
reviewed fix removes it at output time without rewriting the extension.

1. **`src/assembler/reads/overhang/mod.rs` / `extension/probe/mod.rs`:**
   `reads.cached_overhangs(&seq)` pools overhangs from every read matching the
   current contig end. Reads from both generating haplotypes are pooled; the
   pool has no field recording which read pair (or physical molecule) supplied
   an allele.

2. **`src/assembler/extension_helpers/choose.rs::choose_extension`:** at each
   new column the base is the per-column majority of *all* remaining overhangs,
   and remaining suffixes are then filtered to those matching that base. This
   is a local, column-major greedy consensus.

3. **Why it switches haplotypes:** the two variant loci (positions 280 and 480)
   sit at *different offsets* in different overhangs because reads start at
   different positions. Matching at one column therefore cannot eliminate all
   reads of the other haplotype: a read that disagrees at locus 280 may simply
   not reach that column yet, and a read that agrees at 280 can disagree at
   480. Filtering by a single column is not a cross-locus phase constraint. As
   the contig end advances and the pool composition changes, the majority at a
   later locus can be supplied by a different haplotype than the one that
   supplied the earlier allele. Aggregate coverage is being treated as if it
   were a molecule or transitive phase proof. The result is a mosaic contig
   (`G/T`) that is individually covered at each locus but jointly observed by
   no original read pair.

4. **`src/assembler/run_seed/assembly/primary.rs::assemble_primary`** accepts
   extended paths by coverage/support and suppresses only exact contained
   duplicates; **`src/assembler/run/finish.rs`** then ranks supported contigs.
   Neither step consults read-pair linkage, so the mosaic is eligible for
   emission. With zero errors, both true haplotypes and the mosaic all look
   "well supported" by per-locus coverage.

The failure is therefore structural, not stochastic: any greedy column-major
consensus over a pooled, unlinked overhang set is free to combine alleles from
different molecules across distant SNVs.

## 4. Fix already present in the reviewed candidate (re-derived, not authored here)

`src/assembler/run_seed/phase_veto/` implements a withhold-only guard that is a
pure function of (candidate sequence, original read pairs + original FASTQ
qualities):

- `evidence/`: 25-mer flank index (`sign.rs`), Q15-low-quality prefix counts
  (`quals.rs`), distinct original R1/R2 sequence-signature ids (`sign.rs`).
  Duplicate sequences share an id so multiplicity cannot inflate evidence.
- `scan/`: for each read pair, `calls.rs`/`merge.rs` locate R1/R2 against the
  candidate's unique flanks and require the pair to span both loci within
  `min(2 * read_len + 200, 750)`; `pairscan.rs`/`record.rs` accumulate, per
  variant pair, whether any pair directly shows the candidate alleles
  (`ref_seen`) and up to eight distinct original-pair signatures for a
  contradictory combination. `band.rs` allocates only span-feasible pairs and
  is byte-equivalent to the frozen pre-band algorithm (`legacy.rs`,
  `controls.rs`, `equivalence.rs`).
- `detect.rs`/`verdict.rs`/`filter.rs`: a candidate is withheld only when a
  variant pair has **no** directly supporting pair and **>= 8** distinct
  contradictory signatures. Protected MiCall seeds are excluded; the verdict
  is deduplicated and computed with at most two workers, then written back in
  input order.
- `run/finish.rs`: the same evidence vets the long-contig rescue fallback;
  `append_preserving_diversity` keeps the `max-contigs` cap.

This is reference-blind (no reference, panel, truth, score or file input),
uses only original paired reads and their qualities, and never mutates a
sequence or asserts a phase. It addresses the root cause at the decision
boundary: a contig may not claim a cross-locus allele combination unless at
least one original read pair directly observes that combination.

## 5. New adversarial regression control added here

`src/assembler/run_seed/phase_veto/tests/span.rs` adds two deterministic tests
built from pseudo-random read-derived data only:

- `spanning_pairs_withhold_recombinant` — two loci 200 nt apart (inside the
  physical span). Real pairs observe only `GG` and `TT`; the candidate `GT` is
  withheld.
- `beyond_span_keeps_unidentifiable_phase` — the same setup with the loci 500
  nt apart (outside `min(2 * read_len + 200, 750) = 400`). Pairs cover each
  locus but cannot bridge both, so no pair can directly support *or*
  contradict the combined phase; the candidate is kept unchanged. This is the
  phase-negative boundary control: it prevents the guard from over-reaching
  into long-range phase claims it cannot adjudicate.

Both tests are `cfg(test)` only; the release binary hash is unchanged.

## 6. Validation (this run, isolated clone, rustc/cargo 1.93.0)

| check | result |
|---|---|
| `cargo fmt --all -- --check` | RC 0 |
| `cargo test --locked --all-targets` (debug) | 85 unit + 51 contract = 136 passed, 0 failed |
| `cargo test --release --locked --all-targets` | 85 unit + 51 contract = 136 passed, 0 failed |
| named span-boundary tests | both pass |
| CI clippy (`correctness`, `suspicious`, `perf`, `complexity` denied) | RC 0 (25 pre-existing non-denied warnings) |
| `python3 benchmarks/reference_isolation.py` | PASS |
| `rustc --test source_lints/mod.rs` | 6 passed |
| `git diff --check` | RC 0 |
| release binary rebuild | SHA-256 `f7afd756…` unchanged from board pin |

The six previously reviewed veto tests remain present and passing. Protected
invariants re-read in source: `max-contigs` must be `1..=1000`
(`src/assembler/setup/cli/finish.rs`); no 600 nt minimum (600 is only an
extension-loop bound and test literals); no read duplication; production
veto input is original reads/qualities plus protected count only.

## 7. Go / no-go evidence and remaining gates

**GO (source scope):** the fix prevents the error-free, directly contradicted
recombinant in the actual Rust assembler while preserving a correctly phased
full-length contig, is reference-blind and withhold-only, and passes every
deterministic check available to an isolated agent. The new span-boundary
control additionally shows the guard makes no assertion when no pair can
bridge the loci.

**NO-GO (integration/merge), unchanged and human/owner-owned:**
1. Gate owner adjudicates the S118 strict byte-exact MAX exception first
   (veto MAX 1838 nt vs stock 1634 nt, +204 nt expansion).
2. Operator grants the shared exclusive slot (held by the live V9ro PX cutover)
   before any integrated frozen-MiCall A/B or staged-binary use; the GUARD was
   not bypassed here.
3. Clean alternating integrated frozen-MiCall S118 runtime Psi measurement
   (currently NO-GO; direct-native A/B is a different methodology).
4. Founder physical-198 `--mode both` + `>=90%` per-sample floor + strict
   all-real-exponent alignment/runtime Psi.
5. Owner adjudicates the R042 physical exception (MiCall-side remedy is
   forbidden under the frozen-base policy).
6. Owner sign-off and human merge decision on PR #524 / PR #376.

No clinical or molecule-level phase claim is made. Keep the issue open and the
PRs draft until those gates are cleared.
