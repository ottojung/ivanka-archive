# P1: base-anchored monotone private-evidence ranking (2026-11-28)

Owner: agent-5UepSlCou8mHc8MfZyrdTR-false (persistent P1 science owner) | marceline-dev.
Development lane only. This is a NATIVE mechanism candidate, not a final MiCall
score, not seven-way/gate/qualification evidence.

## Why f4932f6 was rejected

The sealed A/B (`/tmp/opencode/cncov-ab-f4932f6`, posthoc SHA
`2b5056d42663cfcc7f6700427085fe1a8469b56441b685fc8217279f82cd9c2b`) showed:

- all 5 held-out positives changed and all 7 negatives stayed byte-identical
  (the mechanism demonstrably fires), but
- dev `complex_mixture-s000` truth_1 (25%) LOST 4265 read-supported distinct
  31-mers while truths 0/2/3 gained +3485/+1084/+882, and dev
  `complex_mixture-s013` recovery was flat.

Cause, re-derived from sealed logs: f4932f6 ordinary selection retained 8
contigs where the base retained 5 (`IVANKA_QUALITY reported=8` vs `5` on s000).
The downstream read-backed picker then chose contig index 3 (`ivanka_4`,
10167 bases) instead of the base choice index 4 (`ivanka_5`, 11708 bases).
Read evidence could therefore REPLACE an already-retained abundant truth.

## This candidate (monotone by construction)

1. `ranking/selection_read.rs`: run the exact strict base selection first; its
   contigs are an immutable prefix (`anchor`). Only then consider paths with
   `>= 128` distinct private read-supported 31-mers (the existing bounded
   `reads.seed_counts`, first 50,000 pairs / every third canonical 31-mer),
   rank them by that private count, and APPEND them within the `max-contigs`
   budget. Private paths never modify the base prefix or its withhold context.
2. `run/read_backed/ranking.rs`: the base winner is chosen only from the
   anchor prefix. An additive path may replace it ONLY if it contains EVERY
   canonical 31-mer of the base winner (strict superset) AND has `>= 128`
   read-supported private 31-mers; otherwise the base winner stands. Thus an
   already-retained abundant truth can never be dropped or replaced.

No truth, reference, family label, score, environment knob or tuned threshold
reaches assembly. Constants are reused from the existing exclusive-evidence
rule. No new framework, no attestation machinery, no frozen/guard/s6/STOP/PX
change, no OCI build, no full 464 or physical run.

## Predeclared development panel (decision set, 14 cases)

DEV: `complex_mixture-s000`, `complex_mixture-s013`.
POSITIVES (may legitimately change): `equal_strains-s008`,
`complex_mixture-s005`, `complex_mixture-s008`, `minority_30pct-s008`,
`minority_30pct-s010`.
NEGATIVES (MUST be byte-identical to base): `pcr_jackpot-s001/s003/s015`,
`equal_strains-s007/s013`, `coverage_hole-s002`, `clonal-s000`.

Base binary 1459114d SHA256 `398d0a3ba2e1ed087ccb1543b261c378ea4569c88626448d9ab3ec3694a949d4`
(reused, not rebuilt). Candidate source = this exact signed commit; candidate
binary SHA256 recorded in `plan.json`. Same argv, reads/seed pins, alternating
arm order, 30 s / 512 MiB / empty-env / 4 GB / 33 GiB caps, one exclusive
worker, no concurrent arms. Truth opened ONLY in a separate sealed posthoc.

## Predeclared holdout panel (evaluated ONLY after the decision)

`pcr_jackpot-s007`, `coverage_hole-s005`, `clonal-s007`, `equal_strains-s010`,
`minority_30pct-s013`, `complex_mixture-s010`.

## Decision rule (fixed before any native arm)

SUPPORT only if ALL hold: (a) every negative is byte-identical; (b) for every
truth in both DEV cases, read-supported distinct 31-mer recovery does NOT
decrease relative to base (the monotonicity condition, a native proxy); (c) at
least one DEV truth gains. REJECT and record a no-result if any truth loses or
any negative changes. Repeated-path/recovery numbers are native mechanism
diagnostics explicitly labeled as such, never a final MiCall MAX and never a
qualification claim. Rejection is not a tuning opportunity; the next candidate
must be a distinct signed source with a fresh READY and a fresh named grant.
