# Bounded native A/B of signed cap24 candidate (x0Ksvf, 2026-11-29)

Prepared-only evidence, no integrated arm, no worker/slot, no frozen/live write,
no image build, no capacity check, no merge. Truth opened only in sealed posthoc
after every output was fixed.

## Exact sources and binaries

- B original base `950fe331…`, preserved native SHA `8569290db7…`.
- M mechanism parent `aaff7a6b…` (PR540 tip, unsigned source), rebuilt in an
  isolated worktree; native SHA `ec5eb83546…` — byte-identical to the preserved
  mechanism binary, confirming the source path.
- C signed cap24 candidate `e0cabf07af1401da18c138e56ff256cd66d93880` (tree
  `c96a90d279…`, parent `96473fdbc5a7…`), `%G?=U`, `verify-otto-commit` OK;
  native SHA `f4c21e5dc7785cb3f5810628caca5a03ac0da1f47416e3bdb784a07b0201c337`.
  An earlier branch tip `96473fdb` failed the release-build structural lint
  (a test file exceeded 50 code LOC); the fix is the signed follow-up commit
  `e0cabf07`, with no production-source change.

## Raw execution result

30 seeded native invocations (6 PCR targets + 4 negative controls × B/M/C) and
30 unseeded default-path invocations: **60/60 exact raw wait status 0**, no
panic, no abnormal exit, no deadline stop. The two runner scripts failed only
while writing the final aggregate JSON after all arms completed; the report was
reconstructed from retained per-case FASTAs, stderr and the raw-status logs
without rerunning any arm. Wall seconds and peak RSS were not retained for the
first 24 arms and are not claimed.

## Seeded native measurements (caller seeds supplied)

| case | B contigs | M contigs | C contigs | B truth31 | M truth31 | C truth31 |
|---|---|---|---|---|---|---|
| pcr_jackpot-s001 | 6 | 15 | 15 | 0.3826 | 0.9867 | 0.9867 |
| pcr_jackpot-s002 | 11 | 15 | 21 | 0.4598 | 0.7302 | 0.9620 |
| pcr_jackpot-s003 | 8 | 15 | 20 | 0.3415 | 0.7676 | 1.0000 |
| pcr_jackpot-s004 | 9 | 15 | 18 | 0.4351 | 0.8060 | 0.9708 |
| pcr_jackpot-s012 | 9 | 15 | 19 | 0.4754 | 0.8201 | 0.9925 |
| pcr_jackpot-s015 | 6 | 15 | 15 | 0.4233 | 0.9885 | 0.9885 |

Mean read-supported truth-31mer recovery B 0.4196 → M 0.8498 → C 0.9834.
C vs M: 4 improved, 0 regressed; C vs B: 6 improved, 0 regressed. This is a
native diagnostic, not final MiCall MAX or a gate result.

Negatives (clonal-s000, clonal-s001, discordant_pairs-s000, minority_30pct-s000):
**4/4 FASTA byte-identical across B/M/C**, `added=0` in M and C. The preregistered
control ID `discordant-s000` was corrected to `discordant_pairs-s000` on the board
before that case ran; no other protocol change.

Novelty audit: C adds 6/5/3/4 extra contigs on s002/s003/s004/s012; every extra
contig has zero canonical-31mer overlap with the M contig set and every C contig
31-mer is observed in the original reads (0 unobserved). These are distinct
read-supported observed fragments, not invented joins; without UMIs they are not
proof of independent molecules.

## Default standard path and false novel paths

Unseeded default invocation (no `--seeds`) produced **byte-identical final FASTA
for B, M and C in all 10 cases** (raw status 0). The cap24 candidate therefore
preserves the default read-backed standard path on this panel; no false novel
path appeared there. A further local source probe removed the numeric cap from
the `standard` predicate entirely (`max_pairs none && seeds none && audit none`);
all 117 unit + 53 contract tests still passed. That probe is a recommendation
for a follow-up signed candidate, not part of the admitted source and not pushed.

## Portable artifact

Pinned patchelf `810d509a…` (0.18.0), exact flags
`--set-interpreter /lib64/ld-linux-x86-64.so.2 --remove-rpath`. Portable ELF SHA
`1ac98bb2180dbf9e3a42c824e49eca3516ac215a0e3df80b69710c5bde08bfef`;
PT_INTERP `/lib64/ld-linux-x86-64.so.2`, empty RUNPATH, unchanged DT_NEEDED, max
glibc symbol 2.34. No OCI build/import, no image ID/digest, no substitution.
Post-build identity gate remains required before any integrated arm.

## Decision

Native evidence supports the cap24 candidate for a separately admitted
integrated final-MAX panel: all raw exits clean, negatives byte-identical,
4/4 PCR improvements over the mechanism parent with zero regressions, distinct
read-supported extra fragments, default path preserved. No merge, qualification,
gate pass or clinical claim. Truth/rival scores remain sealed posthoc diagnostics.
