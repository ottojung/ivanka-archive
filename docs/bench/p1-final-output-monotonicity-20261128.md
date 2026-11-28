# P1: final-read-backed-output monotonicity (2026-11-28)

Owner: agent-FIjQLnoJGG1ZxW6x06JHFl-alien (persistent P1 science owner) |
marceline-dev | issue `13mh3jxJbwPnB2hIZ9JdZx-blush`.
Development lane only. Native numbers are mechanism diagnostics, never a final
MiCall MAX, seven-way result, gate, promotion or qualification outcome.

## Root cause of the 4b1b7c20 no-result

The sealed A/B (report SHA256
`c430b8ed63a837c104ade761764bdc7b506601f94718e9ce3dffb3c4661b5428`) rejected
the prior candidate: all negatives were byte-identical, but the DEV cases lost
read-supported distinct 31-mers. On `complex_mixture-s000` the gate selected
the SAME contig index as base (`base=[4] chosen=[4]`), yet appending one
private-evidence contig changed the anchor's shared-read scoring
(`covered_31mers` 11678 -> 11267, `supporting_pairs` 8713 -> 8229).

Re-derived mechanism: `read_backed/index::build` retains a 31-mer only when it
has at most eight oriented placements. A private contig sharing a repeated
31-mer adds placements past that cap, so the key is removed for EVERY contig;
`scoring::count` then drops the anchor's read pairs at those loci. The anchor's
depth changes, `island::bounds` clips differently and read-supported bases are
lost. A canonical-31-mer superset at contig level cannot prevent this: the
final tiled FASTA is recomputed from all contigs together.

## This candidate

`assembler/run/read_backed/mod.rs` splits selection output at the base anchor:

1. The anchor is indexed, scored, repaired, clipped and tiled in the EXACT base
   contig set (`contigs[..anchor]`). Additive paths contribute nothing to that
   scoring context, so their shared 31-mers cannot re-score or re-clip it.
2. Every additive path is rendered separately with its own index and statistics
   and appended as a distinct `>ivanka_private_N len=...` FASTA entry. The
   final output is therefore a byte-for-byte read-supported superset of the
   base output; an evidence path can only ADD read-backed sequence.
3. `output.rs` holds the common repair/clip/tile render path and the atomic
   FASTA writer; no scoring state is shared between groups.

Selection (`selection_read.rs`), the exclusive-evidence floor, phase veto,
short-shadow withhold and all frozen artifacts are unchanged. No truth,
reference, family label, score, environment knob or tuned threshold enters
assembly; the posthoc scoring remains separate and sealed.

## Falsifiable source-level proof

`tests/final_output_cases.rs` adds two truth-free regressions:

- `additive_superset_is_appended_not_substituted` — a private superset path may
  only be appended, never replace the base anchor.
- `shared_keys_cannot_rescore_the_base_anchor` — a shared 31-mer that is
  dropped from the combined index cannot change which base contig is rendered.

Both pass on this source. The first was run against the exact parent 4b1b7c20
through its public writer: it FAILED there (parent emitted `ivanka_2
len=8000` where the base emitted `ivanka_1 len=4000`), confirming the tests
discriminate the new mechanism. Existing golden contract fixtures `a`/`b` also
continue to match the frozen read-backed FASTA byte-for-byte.

## Predeclared native panel (only under a fresh named coordinator grant)

Base 1459114d67cdcef5176b0507c6c887995196c2f8 vs this exact signed head.
Fourteen decision cases: DEV `complex_mixture-s000`, `complex_mixture-s013`;
positives `equal_strains-s008`, `complex_mixture-s005`, `complex_mixture-s008`,
`minority_30pct-s008`, `minority_30pct-s010`; negatives `pcr_jackpot-s001`,
`pcr_jackpot-s003`, `pcr_jackpot-s015`, `equal_strains-s007`,
`equal_strains-s013`, `coverage_hole-s002`, `clonal-s000`. Six reserved holdout
cases: `pcr_jackpot-s007`, `coverage_hole-s005`, `clonal-s007`,
`equal_strains-s010`, `minority_30pct-s013`, `complex_mixture-s010`.

Alternating arms, 30 s / 512 MiB / empty-env / 4 GB / 33 GiB caps, one
exclusive worker, no concurrent timing arms, truth opened ONLY in a separate
sealed posthoc with holdout scored after the decision. SUPPORT only if every
negative is byte-identical, no DEV truth read-supported distinct 31-mer
recovery decreases, and at least one DEV truth gains; otherwise REJECT/no-result.

No slot is taken here. No OCI/image build, no frozen/guard/s6/STOP/PX/lease
mutation, no full 464 run, no rerun of completed arms, no seven-way or clinical
claim.
