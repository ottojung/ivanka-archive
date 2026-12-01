# Physical exact-coverage diagnostic readback, 2026-12-01

Status: read-only P2 progress; no new qualification gate. Historical alpha.7
source 7dbdbaefb1155f634a760034287cc9d480099bf9, image
73f29f0233da2ecd1ab126178cba4deb9e246bff5a6f770ab021a8f36d71081b.
Not a measurement of today's development champion. P1 remains first claim
on the shared worker. No assembly or MiCall changes were made for this report.

## Reproducible cohort

The implementation in PR #694 checks original read fingerprints, original
checkpoints, exact-module source identity, candidate execution/source/image,
and final consensus digest. All 198 archived receipts are bound; 148 identical
finals reuse verified sidecars, 49 changed finals are recomputed, and R176
has no final MAX. The latter is unavailable, not zero. The exact-coverage
module is the frozen method at 9e51bc1e5622b4a199fd388c4947f82126710c49,
SHA256 3d3b3d38ea83d1a3bb6872ef20cc5a8f1177ee3e6a272c635aa28dd77ba6f4ee.

Against the original Ivanka image (197 comparable cases), full-span breadth
Pareto outcomes are 14 better, 182 ties, 1 worse. Mean supported bases
+16.07614; mean uncovered bases -15.71066. The single R039 regression is
one extra uncovered base, 251 supported bases unchanged, alignment 210→208.
The unique unstitched sequence set and stitched sequence multiset are
unchanged despite removal of three duplicate unstitched entries. This
locates the change downstream, without attributing causality to a specific
frozen MiCall function.

## Stage attribution, not a new acceptance condition

Take the 20 largest absolute supported-base deficits relative to any
verified original rival. This is a deliberately adverse diagnostic panel,
not a representative sample and not a selection rule for assembly.

Seven of these 20 cases already have an unstitched sequence with at least
as many exactly supported bases as the best rival final MAX (R110, R173,
R122, R043, R031, R063, R073). This is an observed stage disparity,
not proof that the raw contig is the correct final consensus. For example
R173 has 8150 supported unstitched bases and only 5332 final supported
bases. R110 has a fully supported 3625-base unstitched sequence and 1388
final supported bases, while the rival has 3198.

Repeated read placements also confound absolute supported-base counts.
For each final sequence separately, count canonical 31-mers whose entire
window lies on positive full-read exact coverage and compare distinct
sets. This is a descriptive sensitivity analysis, not a claim of unique
molecules, long-range phase, truth identity, or genome equivalence.

| Alias | Candidate supported bases | Rival supported bases | Candidate distinct supported keys | Rival distinct supported keys |
| --- | ---: | ---: | ---: | ---: |
| R111 | 1152 | 3449 | 1122 | 1164 |
| R110 | 1388 | 3198 | 1358 | 1766 |
| R173 | 5332 | 6794 | 5302 | 6552 |
| R122 | 1166 | 1674 | 1136 | 1066 |
| R115 | 1977 | 2305 | 1197 | 1182 |
| R138 | 1152 | 1465 | 1122 | 1011 |

Across the preselected 20, the sum of rival-minus-candidate supported-base
counts is 15453; the corresponding sum of distinct supported key count
differences is 3567. These are different units and should not be treated
as an interchangeable percentage of a scientific loss. Three of the 20
have at least as many distinct supported keys as their selected rival.
R173 remains a large distinct-key deficit; R110 also warrants follow-up.
Do not optimize toward redundant length, synthetic benchmark identifiers,
or posthoc evaluator information. Preserve primary alignment gates and
the MiCall freeze.

## Private immutable evidence locators

All raw sequence and sample identity information remains on the benchmark
host. The following files contain alias-indexed diagnostics; paths are
operator evidence locators, not published sequence data.

- /workspace/p2-archived-physical-readback-20261201T1709Z/readback.json
  SHA256 d7fcaf5f7ee0946d8f03a4481600dd53488305d50070b734abaeacb8b34d740c.
- /workspace/p2-alpha7-deficit-stage-audit-20261201T1712Z/combined.json
  SHA256 8e8b3e08f0d2985f6242e2ab4a2a117663fb0b21be1ec41b28676c6f166d866d.
- /workspace/p2-alpha7-distinct-support-20261201T1713Z/audit.json
  SHA256 5575003835fa51e51bd1a1bfcbf721f07f76f00d305ff48350de1165e3ac3bdb.

Next: preserve the exact-source P1 continuation and use these stage
categories for later physical diagnosis. No P0 reopening or P3 work.

## Full-cohort extension, 18:54 UTC

The same distinct-support diagnostic was extended from the adverse
20-case panel to all 198 archived alpha.7 physical cases and every
available original paired observation. For each original arm, the
readback reverified the sidecar, selected final MAX, source image,
read witness, depth table and previously reported metrics. The
archived alpha.7 source binding was verified independently. Exact
identical finals reused original verified depth; changed finals
were recomputed using the pinned module and checked against the
earlier scalar results. No assembly was executed.

| Original comparison | Comparable | More distinct supported keys | Equal | Fewer | Sum of distinct-key differences |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ivanka | 197 | 13 | 184 | 0 | +2867 |
| IVA | 197 | 50 | 132 | 15 | +2787 |
| ABySS | 105 | 18 | 82 | 5 | +10264 |
| Haploflow | 171 | 56 | 105 | 10 | +8111 |
| MEGAHIT | 187 | 46 | 123 | 18 | +14026 |
| SPAdes | 129 | 35 | 74 | 20 | +9010 |
| Velvet | 157 | 39 | 111 | 7 | +29197 |

In 149 of 197 cases, alpha.7 had at least as many distinct
supported 31-mer keys as every available rival. Forty-eight cases
had a deficit against at least one rival. Across the paired
comparisons, eight negative supported-base deltas became
nonnegative distinct-key deltas. The largest adverse key deltas
were R173 (-1250), R110 (-408), R128 (-316), R043 (-279)
and R123 (-261). This does not establish identity, long-range
phase or biological completeness; the primary alignment gates
remain unchanged. R176 is still unavailable for this analysis,
not a zero measurement. Do not reopen P0 or optimize R098.

Private evidence and executable audit:
- /workspace/p2-full-distinct-support-20261201T1853Z/audit.json
  SHA256 f97378d4036b0410243a46ad9f2131b8722a56655dcd64cde8578f96db046e26
- /workspace/p2-full-distinct-support-20261201T1853Z/audit.py

These measurements describe alpha.7, not the current champion.

## Rival-only key stage attribution, 20:34 UTC

For each of the 48 archived alpha.7 cases with fewer distinct supported
31-mer keys than at least one original rival, choose the rival with the
largest negative key-count delta (deterministic tie-break). Subtract the
alpha.7 final supported-key set from that rival's set. Test membership
of these rival-only keys in the union of read-supported keys across
alpha.7's retained unstitched contigs and, independently, its stitched
contigs. Stage files are bound by SHA256 to their archived case evidence.
This is read-only diagnosis of historical alpha.7, not a measurement of
the current champion.

Across cases there are 7,348 rival-only keys absent from the final set.
Both raw-stage unions contain 3,054 (41.6%); 4,294 (58.4%) are absent
from both measured stages. In 28 cases at least one such key is present;
in four (R031, R063, R066, R081) all are present. These counts sum
case-local distinct sets, not globally unique sequence identities.

| Case | Rival-only keys | Present in unstitched union | Absent |
| --- | ---: | ---: | ---: |
| R173 | 1319 | 84 | 1235 |
| R110 | 658 | 246 | 412 |
| R128 | 481 | 148 | 333 |

Large raw supported-length counts can therefore coexist with substantial
missing distinct sequence. The two categories suggest different lines
of diagnosis: evidence already retained but absent in final output,
versus sequence not retained at either measured stage. Neither implies
that the rival's sequence is true, that the keys form a contiguous or
phased path, or that concatenating fragments is legitimate. Preserve
all primary alignment gates; do not change frozen MiCall or use rival
sequences as assembly input. No physical reruns or P0 reopening.

Private evidence: /workspace/p2-distinct-deficit-stage-union-20261201T2033Z/audit.json
SHA256 e172e53574b0111c36a0c6efea9942775a2a70a7357dd50f7cb748f26350289f.

## Whole-read-contained windows, 21:05 UTC

Positive exact coverage at each of 31 adjacent positions does not prove
that a single full-length exactly matched read spans those positions.
For example two adjacent, nonoverlapping exact placements can give
positive base coverage on both sides of a join without witnessing any
31-mer crossing it. Therefore the earlier distinct-key calculation is
a positive-base-window diagnostic, not necessarily a directly witnessed
window count.

The same 48 preselected adverse alpha.7 cases and the same selected
rival per case were independently reanalysed using the pinned frozen
exact-match iterator. For a full-read placement [a,b), a 31-mer start
is witnessed only in [a,b-30). Difference arrays reconstruct both
original base-coverage tracks (verified against the prior metrics and
the rival's full per-base sidecar), as well as the direct-window track.
A fixture with adjacent nonoverlapping exact reads verifies the
distinction. Inputs, source, final and archived raw-stage provenance
were rechecked. No assembly or frozen pipeline was rerun.

The 7,348 earlier rival-only keys become 7,102 directly witnessed
rival-only keys; 3,034 (42.7%) occur in both archived raw-stage unions,
and 4,068 (57.3%) are absent. Twenty-eight cases have some such keys
present and four have all present, as before. R082's selected-rival
deficit of five becomes a tie. The largest remaining directly
witnessed deficits absent in raw output are R173 (1,239), R110 (412),
and R128 (333). The earlier selected rival and case roster are kept
fixed; this is not a new adverse-case census or new gate.

Read-only evidence:
- /workspace/p2-whole-read-window-attribution-20261201T2104Z/audit.json
  SHA256 53c108237f05b32c1643a553aef99d1a968eea88987438f9cc7f40e45caed377
- /workspace/p2-whole-read-window-attribution-20261201T2104Z/audit.py

The new result refines the diagnostic without replacing the required
Intent 014 base-coverage tracks or inferring biological truth, genome
membership, or long-range phase. These measurements remain historical
alpha.7, not the current champion.
