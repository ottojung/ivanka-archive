# P1 additive unique-kmer candidate: compact provenance (2026-11-30)

## Exact source and publication

- Candidate branch pushed:
  `agent/Hk3PHC7HqJAHXr3czdz15m-wrinkles-additive-unique-kmer-20261130`
- Remote/local head: `7bfaa82a9ab49fef8ebd8dc6d82e09ff7317b68e`
  (verified equal with `git ls-remote --heads origin`).
- Base: exact `7a445488c0acc69045f08628287533ca6e331be8` (paired-fragment fix
  on `950fe331dfcd857011bfd63f9eeca92462708545`).
- Tested source patch sha256:
  `5d69b032a0ec7bdbd323ac50ca6f38b71de6305c485c42592f5fbcc4e5fd7596`.
- Signed commits use Otto Jung author/committer and the actual agent co-author
  trailer; `verify-otto-commit` passes. No force push, no history rewrite.

## Objective (predeclared before the run)

Keep the exact `7a445488` native-fragment allocation and caller cap unchanged.
Use only slots it leaves free, filling them with **intact** observed candidates
ranked by not-yet-represented canonical 31-mer identities, then distinct
observed-pair support, with deterministic ranked-order ties. No trimming, no
displacement, no truth/family/reference input.

## Bounded seeded native differential (25 cases)

Same empty-env CLI and sample-derived `--seeds` for both arms; truth opened only
after both arm FASTAs and read-derived stats, used solely for a posthoc
canonical-31-mer diagnostic. All invocations rc=0.

- PCR jackpot (16): 3 improved, 0 regressed, 13 unchanged.
  - s006 0.9970 → 1.0000; s010 0.9621 → 0.9984; s013 0.9682 → 0.9805.
- Weak PCR cases s002/s003/s004/s012 unchanged: baseline consumed all 16 slots.
- Held-out non-target controls (9): byte-identical FASTA, same contig counts.
- All baseline contigs preserved byte-for-byte in all jackpot cases; cap kept.
- Tests: 119 unit + 51 contract passed; fmt clean; reference isolation PASS.
- Rejected variants preserved separately: end trimming (5 regressions) and
  whole-allocation greedy novelty (3 regressions). Neither is in this source.

## Verification / review boundary

This is isolated native evidence, not an integrated MiCall result. No full 464
replay, physical comparison, all-r gate, OCI build, frozen write, worker, STOP,
lease or PX action. Raw per-case FASTAs/logs/hashes are retained locally at
`/workspace/ivanka-p1-additive-unique-kmer-20261130/additive-runs/` and are
deliberately excluded from this compact evidence branch.

FIjQL owns selection and holdout decisions; Aqwmg owns later integrated
boundaries. Coordination notes are included in this branch root.
