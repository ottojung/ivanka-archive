# Default CLI trace and A/B — why read-derived additions do not fire (x0Ksvf, 2026-11-29)

Prepared-only evidence; no shared slot, frozen edit, capacity/space gate, image
build, full replay or merge. No previously posted seeded panel was repeated.
Truth was opened only in sealed posthoc after all 30 default outputs were fixed.

## Two gates in the unseeded default path

1. `src/assembler/run/finish.rs` called `native_fragments::retain` only inside
   `if skip_matching_seeds.is_some()`. An unseeded invocation has
   `config.seeds = None`, so retention was never invoked. The earlier cap24
   candidate did not change this gate; it only changed a numeric budget and its
   standard predicate, which is why all 10 unseeded outputs were byte-identical.
2. Even when retention is invoked, the default path calls
   `read_backed::write`, which emits the dominant contig plus only those
   additional contigs that pass `ranking::additional`. Its coverage condition is
   `statistics.coverage[i] * 5 >= positions * 4` (at least 80% of contig
   positions read-covered). Instrumented trace on `pcr_jackpot-s002` (throwaway
   build, not pushed) shows every contig far below that threshold: contig 0
   coverage 120 / positions 228; the retained 270-bp fragments coverage 120 /
   positions 240; all others 60 / 120. No contig passes the 80% gate, so the
   selector emits contig 0 alone — the same dominant path as the base binary.

`IVANKA_NATIVE_FRAGMENT_TOTAL added=5..9` in the candidate's default stderr
confirms gate 1 was removed; the final FASTA still matches the base byte-for-byte
because gate 2 rejected every added fragment as an additional path.

## Preregistered default CLI A/B (30 invocations, all raw wait status 0)

Arms: B base 950fe331 native `8569290d…`; M mechanism parent aaff7a6b native
`ec5eb835…`; D separate signed diagnostic candidate
`science/default-path-read-derived-retention-HxQt-20261129` at exact head
`6d03f49bfa18b5a8ffd835edfb4a3c4003c85047` (`%G?=U`, verify-otto-commit OK),
native `2e8586edf9bdc9ee140ed3aa9962af805960025b9da9545e3741622997918982`.
D changes one source hunk: call `retain()` unconditionally, same read-derived
ranking, no flag, no external seeds, no cap24 change. At exact tree: cargo fmt
rc0; 117 unit + 51 contract tests pass; reference isolation PASS.

Cases: 6 PCR targets (s001, s002, s003, s004, s012, s015), clonal-s000/s001,
a deterministic read-derived trace library (742 reads from one component plus
20 copies of one distinct pair from a disjoint component; FASTQ SHA `f6284d7b…`
/ `8059cb12…`), and independent minority control minority_30pct-s000.
No `--seeds`, empty environment, 30 s deadline, alternating arm order.

Result: **30/30 raw wait status 0**; **10/10 final FASTA byte-identical across
B/M/D**, including all PCR targets and all negative controls. Sealed posthoc
truth-31mer recovery mean B 0.1043, M 0.1043, D 0.1043; 0 improved, 0 regressed.
D's retention log shows added=5..9 on PCR targets and added=0 on clonal, trace
and minority controls (no false novel paths).

## Decision

The preregistered SUPPORT condition (>=4/6 PCR improvements with 0 regressions)
FAILED. There is no evidence for an integrated default-CLI improvement from
unconditionally firing retention, so no default-path candidate is proposed for
admission and cap24 is not promoted as a default fix. The conditional D branch
is retained solely as a documented negative-result diagnostic, not for merge.
Any future default-path change would have to alter the additional-path rule
itself (not merely the retention gate), which is a larger scientific change
requiring new preregistration and adversarial control evidence.
