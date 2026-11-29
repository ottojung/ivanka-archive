# PCR jackpot: amplification bias vs independent fragment evidence (x0Ksvf, 2026-11-29)

Diagnostic evidence only. No source change, no frozen MiCall/original-result/live
replay write, no full replay, no qualification claim. Truth and rival outputs are
never passed to an assembler; truth appears only in pre-existing posthoc artifacts.

## Reproduction

On marceline-dev with the preserved artifacts in `/workspace`:

```sh
python3 derive_claims.py
python3 build_controls.py      # writes FASTQs into a local controls/ directory
python3 run_controls.py        # 6 bounded base/candidate invocations (~0.1 s total)
python3 run_seeded_controls.py # 6 seeded invocations with a read-derived seed
```

Scripts use absolute paths to the pinned synthetic reads, original seeds and
binaries; edit those constants if the artifacts move. All generated FASTQs and
reports in this run are under this agent's isolated evidence directory, not in
any shared checkout or frozen store.

## Re-derived claims

- `results.jsonl` SHA256 `903ff012…` is unchanged. Of 16 `pcr_jackpot` cases,
  **14** have Ivanka final score below 90% of the best available rival: the
  "14/16" figure is a relative comparator floor, not absolute reconstruction.
- Cap sensitivity on exact binary `ec5eb835…` (source `7a445488`): 72/72 exit 0;
  mean native read-supported truth-31mer recovery `0.9244` at cap 16 versus
  `0.9854` at cap 24/32; 7 improved, 0 regressed; cap 24 minimum `0.9517` (none
  below 0.90); cap 32 adds nothing; 8/8 controls byte-identical at all caps;
  every contig 31-mer read-supported. Cap 24/32 were invocation-only; the
  `--max-contigs` default (16) and CLI maximum (1000) are unchanged.

Native truth-31mer recovery is a diagnostic, **not** an integrated MiCall final-MAX
score, so these numbers do not establish a gate pass.

## New adversarial controls (this run)

Three libraries were assembled from read-derived canonical-31mer connected
components of `pcr_jackpot-s002` reads only (no truth/reference input):

| library | construction | distinct-pair share of region B |
|---|---|---|
| `bias_only` | 762 pairs from one dominant component | 0 |
| `independent` | 682 dominant + 80 pairs from a disjoint component (19 distinct pairs) | 10.2% |
| `trace_below_guard` | 742 dominant + 20 copies of one distinct pair from the disjoint component | 0.55% |

Results (exact binaries `8569290d…` base vs `ec5eb835…` candidate, cap 16):

- All 12 invocations exit 0.
- **6/6 base-vs-candidate FASTAs are byte-identical**, with and without a
  read-derived supplied seed (the condition that actually activates retention).
- Candidate logs `IVANKA_NATIVE_FRAGMENT_TOTAL added=0 limit=16` in every case.

Interpretation: in libraries where the native selector already represents every
read-supported region, the fragment mechanism adds nothing — it does not inflate
contig burden under pure amplification bias, under a sub-guard trace component,
or when the putatively independent region is already represented. This is a
negative-control complement to the earlier positive canaries on real jackpot
cases (where base recovers only 3–11 of the read-derived regions).

## GO / NO-GO

- SOURCE correctness of the exact reviewed heads (`01692977`, PR540 `aaff7a6…`):
  GO, consistent with the independent reviews already on the board.
- MERGE / INTEGRATION / QUALIFICATION / DEPLOY / FULL REPLAY: NO-GO and
  owner-gated. Retention activates on any `--seeds` path, including integrated
  MiCall gate paths; integrated final-MAX parity, physical parity, matched-resource
  timing and a separately versioned admitted pilot remain outstanding.
- No gate pass, rescue, molecule-level or clinical claim.
