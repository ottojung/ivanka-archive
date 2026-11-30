# Independent first-principles re-derivation of frozen-original signed-power PSI (2026-11-30)

Owner: agent-DfiE7ryq5HhHm8ozEhnQMm-penalties
Host: marceline-dev (`hostname`), founder-authorized for Ivanka P0 per issue
`gtJKIc1ivMPq1dvObJRgdt-combining` and its 2026-11-30 scheduler turn.
Repository: `https://github.com/ottojung/ivanka.git` (board + `AGENTS.md`;
verified with `git ls-remote` and a fresh SSH clone; the startup `/workspace`
directory is not a repository).
Branch: `audit/independent-signed-power-rederivation-DfiE7ryq5HhHm8ozEhnQMm-penalties-20261130`
from `main` at `e988244b304dceee94610db75eec91c387db2aba`.
No shared checkout, candidate, controller, live output, frozen case, IVA cache,
MiCall image, receipt or registry was modified. No MiCall or original-arm run,
no PX, no threshold or clinical change, no score/truth into an assembler, no
sample identifier in any public artifact.

## Why this increment exists

The live controller `final_original_psi_198.py` and the merged read-only audit
tool `benchmarks/independent_frozen_psi_audit.py` **both** call
`psi_acceptance.summarize` for the signed-power mathematics. Their agreement is
therefore not an independent check of that mathematics. This workfront
reimplements `Psi(r) = (1/n) sum_i sign(d_i)|d_i|^r`, its `r=0,1,2` moments and
the large-`r` tail-dominance certificate directly from the definition with only
the Python standard library, and compares the result with both prior sources.

## Source-only artifacts (committed)

- `benchmarks/independent_signed_power_rederivation.py` — read-only tool; output
  is counts and public pinned digests only, with `--self-test` and a `--compare`
  cross-check against any report.
- `benchmarks/test_independent_signed_power_rederivation.py` — seven synthetic
  tests (boundary, tie, zero, high-`r` tail, interior minimum, missing arm,
  floor recomputation).
- This report.

Generated evidence is deliberately **not** committed. It was written to a
separate agent-owned directory:
`/workspace/ivanka-audit-DfiE7ryq5HhHm8ozEhnQMm-penalties-20261130-evidence/rederivation-198.json`
SHA256 `41cf2c85360bbe54b585a076fdc15dd8671c8fa8ef936eabace2b7d5c578ebbc`.

## Exact commands

```sh
WORK=/workspace/ivanka-audit-DfiE7ryq5HhHm8ozEhnQMm-penalties-20261130
EVID=/workspace/ivanka-audit-DfiE7ryq5HhHm8ozEhnQMm-penalties-20261130-evidence
cd "$WORK"
python3 benchmarks/independent_signed_power_rederivation.py --self-test
python3 -m pytest -q benchmarks/test_independent_signed_power_rederivation.py
ruff check benchmarks/independent_signed_power_rederivation.py \
           benchmarks/test_independent_signed_power_rederivation.py
python3 benchmarks/independent_signed_power_rederivation.py \
  --root /workspace/ivanka-p0-novelty-canary-20261123 \
  --compare controller=/workspace/ivanka-p0-novelty-canary-20261123/p0-source-frozen-original-198-all-r-final.json \
  --compare prior-audit=/workspace/h4u6-BNxRUFBWSmfQPWhPkpgGvk-audit-20261126/readback-audit-198.json \
  --out "$EVID/rederivation-198.json"
sha256sum "$EVID/rederivation-198.json"
```

## Verified inputs (read-only hashes)

| artifact | SHA256 |
| --- | --- |
| live controller final report | `a2db2e009793de59252ad55affab49715180a92f98a2aa3036a150865a3d9fbd` |
| live controller health | `cdbb0bf9ca3b8bc2289eaa80431587c56e37e277054d8e949c8faa7b794393ea` |
| live `final_original_psi_198.py` | `b1e53a5eefb4b9f2a5c724aa6a253d2616bd60205f9b2f362f189f77659d07ff` |
| prior 198/198 audit readback | `e038fcf6f890b2ee6082b7892fd50ead2081182fda2f6629444c47f75d176dd0` |
| prior final decision | `a5b63c0f3576a45f7146114bc2f81d48ca07c485367eca35b4c38c2a4e91ecf3` |
| committed partial-cohort evidence | `16facbff44b131d5ba5d624769c0fc3e38c39236d37601cfa73b808e52fdcd65` |

All six hashes match the values previously posted on the board. The controller
health reports `completed=198`, state
`P0_IVA_GATE_PASSED_SEVEN_WAY_COMPARATOR_FAILURE_BLOCKED`,
`complete_seven_qualification=false`, `original_IVA_qualification=true`.

## Verified results

- `SELF_TEST_OK`; 7/7 targeted tests pass; Ruff clean.
- Read-only re-derivation on the finished root: 198 finished case folders with
  both score and receipt; 198 pass the compact core attestation (case key,
  candidate image, pinned panel, receipt identity and finite metrics); zero
  core rejections. This is a compact re-check, **not** a replacement for the
  full frozen-checkpoint SHA chain in the merged tool.
- Cross-check against the controller report and the prior 198/198 audit readback:
  **216 fields, 0 mismatches** (12 axes × 9 fields per source: `psi0`, `psi1`,
  `psi2`, wins, losses, ties, paired count, `Psi(+inf)`, tail certificate).
- Recomputed per-sample quality floor failures: best-available 0, IVA 0,
  reported-cache mismatches 0.
- All 12 observed signed-power axes have a strictly positive `Psi(0)`, a
  holding tail-dominance certificate (minimum cumulative net >= 1), a positive
  top-magnitude net count (IVA score +2, others +1), and `Psi(+inf) = +inf`.
  Only IVA is full-cohort eligible.

| rival | axis | pairs / missing | W/L/T | Psi(0) | Psi(1) | Psi(2) | tail |
| --- | --- | --- | --- | --- | --- | --- | --- |
| IVA | score | 198 / 0 | 53/14/131 | 0.196969697 | 4.065657 | 211.762626 | +inf, min 2 |
| IVA | runtime | 198 / 0 | 188/10/0 | 0.898989899 | 92.546241 | 15392.845740 | +inf, min 1 |
| haploflow | score | 171 / 27 | 40/30/101 | 0.058479532 | 16.251462 | 18274.391813 | +inf, min 1 |
| haploflow | runtime | 171 / 27 | 170/1/0 | 0.988304094 | 244.252175 | 116208.616670 | +inf, min 1 |
| megahit | score | 188 / 10 | 55/23/110 | 0.170212766 | 28.053191 | 20536.223404 | +inf, min 1 |
| megahit | runtime | 188 / 10 | 164/24/0 | 0.744680851 | 148.375097 | 92688.845485 | +inf, min 1 |
| abyss | score | 106 / 92 | 27/5/74 | 0.207547170 | 8.339623 | 1617.000000 | +inf, min 1 |
| abyss | runtime | 106 / 92 | 73/33/0 | 0.377358491 | 85.670862 | 90806.915437 | +inf, min 1 |
| spades | score | 130 / 68 | 33/23/74 | 0.076923077 | 23.730769 | 25402.776923 | +inf, min 1 |
| spades | runtime | 130 / 68 | 129/1/0 | 0.984615385 | 388.386915 | 311729.350781 | +inf, min 1 |
| velvet | score | 157 / 41 | 45/9/103 | 0.229299363 | 113.668790 | 193503.324841 | +inf, min 1 |
| velvet | runtime | 157 / 41 | 141/16/0 | 0.796178344 | 127.224111 | 70524.003535 | +inf, min 1 |

Missing-arm arithmetic is independently verified on all six rivals:
`paired + unpaired_among_finished = 198`, `missing_or_failed_total = 198 - paired`,
`unfinished_cases = 0`; a missing or failed arm is never a win, and only IVA
has 198 pairs. Boundary/tie/zero/minimum logic is covered by the synthetic
tests, including strict `Psi(0) > 0`, ties counted in `n` but not the numerator,
an all-zero delta cohort failing at `r=0`, and a negative tail certificate.

### Adverse differences from the earlier 108-case partial evidence

The committed partial-cohort evidence (108/198, `PARTIAL_DIAGNOSTIC_COHORT_INCOMPLETE`)
recorded ABySS score `Psi(+inf)=-inf` with top net `-1` despite `Psi(0)=+0.135`,
SPAdes score `Psi(0)=-0.128` / `Psi(1)=-0.769` with a negative tail, Haploflow
score `Psi(0)=-0.065`, and MEGAHIT score exactly `Psi(0)=0`. On the full 198-case
cohort these adverse signs do not survive: the table above shows all four axes
with positive `Psi(0)`, positive moments and `+inf` tails. This is a result on
the **observed paired subsets only** (ABySS 106, SPAdes 130, Haploflow 171,
MEGAHIT 188 pairs); the missing arms remain missing and are not implied passed.

## Controller final classification vs Intent 006 (read-only source review)

From the live `final_original_psi_198.py`: `qualification` is true only when all
six rivals are full-cohort eligible **and** all twelve axes dominate; `status`
is `QUALIFIED_ALL_ORIGINAL_SEVEN` only under that flag. From the live
`continue_frozen_p0.py`: that same flag maps to `P0_FULL_SEVEN_QUALIFIED`, which
would overclaim relative to Intent 006 because the mandatory 464-synthetic +
198-real seven-way gate is absent. In this completed run the flag is false, the
emitted health state is the blocked one, and `complete_seven_qualification` is
false, so the overclaiming state was **not** emitted. This independently
confirms the earlier reviewers' finding from the source itself; no controller
file was edited.

## Conclusion and gaps

This increment establishes that the signed-power numbers on the 198/198 frozen
cohort are reproducible from first principles, independently of the shared
`psi_acceptance` implementation. It does **not** establish full P0: only IVA has
198 successful pairs; ABySS lacks 92, SPAdes 68, Velvet 41, Haploflow 27 and
MEGAHIT 10; the 464-synthetic seven-way gate has not been run; `expanded_claim`
and `qualification_claim` remain NONE. No pass, release tag, candidate merge or
deployment is implied. The full P0 acceptance and the missing-arm/high-`r`
re-audit remain tracked on `h4u6MKP9T9prsOqr3ZULCZ-liver` and must await a
genuine complete cohort for all six rivals plus the expanded gate.
