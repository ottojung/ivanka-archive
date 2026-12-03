# Intent 022 — Opt-in benchmark artifact retention

A benchmark execution directory is not a permanent record of the
container filesystem. All phases, assemblers, remap, pilots and retries
must use the same explicit allowlist in `benchmarks/retention_policy.py`.
Any file not listed (or matching an explicitly scoped pattern) is disposable
after proven terminal ownership, durable metric extraction and verification.
There are no extension-wide wildcards or retained whole directories.

The immutable original input datasets, campaign-level manifests, ledgers,
receipt indexes and published measurements are outside the per-arm filter.
No qualification, scoring, scheduling, resource cap or MiCall change is
authorized by this intent. A live, unsealed or ambiguous execution is
never disposable. An old immutable receipt that pins an otherwise unlisted
file requires a separately verified migration, not a silent exception.

## Metric dependency audit

- Covered and uncovered alignment and synthetic truth admission: exact
  `conseq.csv`, `conseq_all.csv`, generating truth outside the arm.
- P0 weighting: `nuc.csv` Q15 counts and `remap_counts.csv` raw/unmapped
  counts; these must remain logically byte-identical.
- Nucleotide depth and soft clips: `nuc.csv`; region concordance:
  `concordance.csv`; reference coverage and depth:
  `genome_coverage.csv`; multimap statistics: `multimap_depth.csv`,
  `unique_aligned_fragments.csv`, `remap_counts.csv` and named stderr logs.
- Contig count, span, unknowns, duplicates and k-mer redundancy:
  `contigs.csv`, `stitched_contigs.csv`, `unstitched_contigs.csv`.
- Exact read coverage: `exact_coverage.csv` and `exact_coverage.json`
  (original reads remain outside the arm).
- Remaining named outputs in `podman_full_micall.OUTPUT_NAMES` are
  digest-bound historical score/diagnostic products. Preserve them and
  their lossless variants; no arbitrary CSV or JSON is permitted.
- SAM mapping/CIGAR diagnostics are reduced to a small sealed aggregate
  before removal; raw read-level SAM, FASTQ, mapping CSVs and Bowtie
  indices are not persistent artifacts.
- Runtime, peak memory, instruction counts, provenance and failure
  diagnostics come from named execution/guard receipts, logs and timers,
  not disposable intermediate files.
- Native contigs, seeds and assembler logs may be kept only at the named
  files within a single `assembly_<tool>/` directory.
- Historical shared-mask/unphased research requiring raw read-level
  mappings must rerun MiCall against original inputs; this is not a
  published benchmark metric. The explicitly source-bound legacy
  Unicycler H192 input correction is not eligible for generic deletion.

Every policy expansion must name its scientific reader or immutable
receipt dependency and include a regression test. Historical cleanup uses
`python3 -m benchmarks.clean_run RUN_PATH --apply` (omit `--apply` for
dry-run), with explicit refusals for unavailable proof. Never use this as
a disk-space launch gate.
