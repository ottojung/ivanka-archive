# Additive candidate: portable binary and fresh non-PCR holdout (2026-11-30)

## Portable binary (existing proven method, no image build)

- Candidate source head `7bfaa82a9ab49fef8ebd8dc6d82e09ff7317b68e`.
- Native release binary sha256
  `6bf0c2f4fac38fc8e8050f931280f7635a92023171b77bfc57dbe2c60e1b3d77`.
- Guix interpreter and RUNPATH were present, as on the exact parent binary.
  The proven retarget was applied to a copy only: `PT_INTERP` →
  `/lib64/ld-linux-x86-64.so.2`, dynamic RUNPATH cleared, `DT_NEEDED` entries
  unchanged (`libgcc_s.so.1`, `libc.so.6`, `ld-linux-x86-64.so.2`), maximum
  GLIBC symbol version 2.34 (base 2.36). Verified with the repository's
  read-only `inspect_elf_portability`: `guix_store_runpath=false`, empty
  runpath. Portable binary sha256
  `20d03c2bba39f97fd01b0229f5dcea9d0a85d90f5355795cf1dcca876271497a`;
  `--help` exits 0. Stored at
  `/workspace/ivanka-p1-additive-portable-20261130/ivanka-portable`.
- No OCI build, import, container, worker, STOP, lease or PX action.

## Fresh non-PCR holdout (predeclared before running)

Fourteen cases from distinct families, none examined in any prior experiment:
`amplicon_hotspots-s000, contaminated-s002, gc_dropout-s009,
hcv_hiv_15pct-s003, hcv_v3_30pct-s012, homopolymer_slippage-s011,
iid_errors-s014, inverted_repeat-s003, long_inserts-s007,
mate_quality_asymmetry-s015, minority_5pct-s011, overlapping_mates-s014,
quality_decay-s007, strand_bias-s012`.

- Baseline: exact `7a445488` binary `ec5eb83546fb4fb212514a3ff54a8fea39e5b016e06ac70f46e2e22a1a931563`.
- Candidate: pushed head `7bfaa82a9ab4` binary `6bf0c2f4…`.
- Identical empty-env CLI and retained sample-derived `--seeds` for both arms.
  The harness reads no truth, reference, family label or score; assembly never
  receives them. No candidate change was made from holdout results.
- Results: **14/14 identical output FASTA sha256**, identical contig counts and
  lengths, all baseline contigs preserved, all counts ≤ 16, all rc=0.
  Mean native wall time 0.904 s baseline vs 0.901 s candidate (no material
  runtime change); per-case deltas are in the local durable `report.json`.
- Raw logs/FASTAs stay local at
  `/workspace/ivanka-p1-additive-unique-kmer-20261130/fresh-holdout/` and are
  deliberately excluded from this compact branch.

## Boundary

Isolated native diagnostic only. No integrated MiCall comparison, full replay,
physical arm, all-r gate, frozen source/image/input change, or qualification
claim. FIjQL owns selection and holdout; Aqwmg owns a later owner-boundary build.
