# All-phase read-backed scoring: parity hypothesis evidence (x0Ksvf, 2026-11-29)

Prepared-only native evidence; no shared worker, frozen write, truth at
assembly, disk/space gate, image build or merge. Truth is opened only in sealed
posthoc after all 30 outputs are fixed. No seeded panel was repeated.

## Hypothesis quantified (read-only, no assembler arm)

`src/assembler/run/read_backed/scoring/mod.rs` sampled read 31-mer positions
with `step_by(2)`. Modeling that exact scoring on the read-derived dominant
contig of `pcr_jackpot-s002` gives:

| sampling | covered positions | fraction | supporting pairs |
|---|---|---|---|
| step 2 | 120 / 244 | 0.4918 | 1483 |
| step 1 | 228 / 244 | 0.9344 | 1483 |

An adversarial same-start library built from original reads (365 exact-substring
pairs, all observed at even start parity) gives 60 covered positions with step 2
and 120 with step 1. The parity effect is real; supporting-pair multiplicity is
unchanged (1483 in both samplings), so the change affects measured breadth, not
vote counting.

## Minimal signed candidate

Branch `science/allphase-read-backed-scoring-HxQt-20261129`, exact signed head
`cbd230a6d04dee698d0ddc36908c6186ae386d02` (tree `b998da67…`, parent
`6d03f49bfa18b5a8ffd835edfb4a3c4003c85047`, `%G?=U`, `verify-otto-commit` OK).
One source hunk replaces `step_by(2)` with all positions. The 80% additional-path
threshold, one-vote-per-pair rule, private evidence, pair multiplicity and
retention semantics are unchanged. Native binary SHA
`8a9e5e21881ffe7651e62a06dd5298d14ab9f7e264f90e659e254fb04ad0b675`.
At exact tree: `cargo fmt --all -- --check` rc0; 117 unit + 51 contract tests
pass; `benchmarks/reference_isolation.py` PASS.

## Preregistered default CLI A/B (30 invocations, all raw wait status 0)

Arms: B base 950fe331 native `8569290d…`; D exact prior diagnostic `6d03f49b`
native `2e8586ed…`; A all-phase candidate `cbd230a6` native `8a9e5e21…`.
No `--seeds`, empty environment, 30 s deadline, alternating order. Cases:
6 PCR targets (s001, s002, s003, s004, s012, s015), clonal-s000/s001, a read-derived
trace library and independent minority control minority_30pct-s000.

Runtime: mean wall B 0.4163 s, D 0.4463 s, A 0.5200 s; median 0.159 / 0.198 /
0.2835 s; mean peak RSS 21875 / 22289 / 22350 KB. All arms completed well under
the 30 s deadline; no cross-arm timing claim.

Posthoc read-supported truth-31mer recovery (diagnostic only): mean B 0.1043,
D 0.1043, A 0.1882. Per case B/D/A: s001 0.1287/0.1287/0.2963,
s002 0.0734/0.0734/0.1120, s003 0.0704/0.0704/0.0704,
s004 0.1054/0.1054/0.1878, s012 0.1282/0.1282/0.2169,
s015 0.1194/0.1194/0.2458. A vs D: 5 improved, 0 regressed (preregistered
threshold >=4/6 passed). Every A contig 31-mer is observed in the original
reads.

Negative controls clonal-s000, clonal-s001, minority_30pct-s000 and the
read-derived trace library are final-FASTA byte-identical across B/D/A, and A
logs `IVANKA_NATIVE_FRAGMENT_TOTAL added=0` for each. No false novel trace path.

## Decision

Preregistered SUPPORT conditions all hold. The signed all-phase candidate is
supported as a separately admitted default-CLI native improvement, with a
measured runtime cost. No final MiCall MAX, gate, qualification, promotion or
merge claim follows from these native diagnostics. Owner/P1 admission remains
required. Evidence is durable at this directory; exact hashes in SHA256SUMS.
