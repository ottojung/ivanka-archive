# Ivanka's cumulative, binding intents

**These requirements are conjunctive except where a later founder decision explicitly supersedes an earlier requirement.** Intent 018 supersedes all earlier free-space admission thresholds. Intent 021 supersedes comparative runtime, IVA-only P0 and P0–P2 completeness blockers.
A release or benchmark result is not a valid completion claim unless it
meets every applicable architectural, scientific, and numerical requirement.
The [founder-ordered work programme](../bench/ordered-work-20261121.md)
now treats P0 as reopened (December 1–2 UTC). P1 follows a demonstrated
P0 numerical pass, then P2 and P3; PX backfills in parallel. Intent 021
uses weighted covered alignment for P0, unweighted covered alignment for P1,
and complete seven-assembler RAM rows. Missing evidence is deferred to P3;
no incomplete row is a victory or a numerical RAM failure. Synthetic admission
requires a single witness among the 17 assemblers with >=95% reconstructed
length and >=50% similarity for each generating truth. The Rust-only, default-invocation, enhanced benchmark, public Assembler
Bench, HXB2-derived synthetic-truth, tool-neutral evaluation, comprehensive diagnostics, soft clipping,
exact coverage, all-pairs Ψ, fork-only MiCall source, and dedicated per-assembler branch/image
requirements **all apply now**;
they do not replace or loosen the original objectives and gates. The
seven-way gate is not optional or deferred.

| Intent | Binding requirement | Status |
|---|---|---|
| [001 — Rust-only production execution](001-rust-only-execution.md) | The entire read-to-FASTA implementation is Rust; MiCall directly invokes its binary | Implemented in native alpha.3; 198 gate passed, expanded pending |
| [002 — unconfigured, identical invocation](002-default-invocation-parity.md) | Empty child environment, three required read/output arguments plus optional same-sample read-derived G2P `--seeds`, built-in defaults, same MiCall execution during benchmarks | Verified on native alpha.3 with original 198; expanded pending |
| [003 — reference blindness and evidence](003-reference-blindness.md) | No known/reference-derived genomes, reference panel, or scoring feedback influence assembly or contig selection | Binding now; continue enforcing |
| [004 — numerical benchmark objective](004-dominant-sequence.md) | Maximize source-attested MiCall benchmark scores; synthetic evaluation scores every generating truth at ≥15% abundance, without a contig-count mandate | Binding now; quantitative |
| [005 — authentic 198-sample qualification](005-physical-198-qualification.md) | Historical IVA gate; current P0 uses all six rivals, alignment and RAM under 021 | **PASS for tested native v0.1.0-alpha.4** on 198/198; expanded seven-way remains NOT PASSED |
| [006 — expanded seven-assembler qualification](006-expanded-qualification.md) | 198 original real + 464 diverse synthetic samples; beat all six competitors with strict, separate, all-r alignment and RAM gates under 021 | **Required now for completion/release; not yet passed** |
| [007 — independent Assembler Bench](007-assembler-bench.md) | General-purpose, cohort-driven assembler comparison application; no project-specific acceptance vocabulary in the website, each cohort defines its own assembler roster | Published at `/bench/`; remove legacy project-centric presentation and deploy cohort-driven rosters |
| [008 — source-pinned viral truth](008-hxb2-synthetic-truth.md) | HXB2/recombinant HIV plus four source-pinned mutated HCV/HIV and HCV/V3 families, each with ≤5% untargeted mutations | **464-case source model implemented; expanded gate pending** |
| [009 — assembler-neutral framework](009-neutral-metrics-and-pairwise-dominance.md) | General comparison contract for any tool in a cohort; no privileged Ivanka baseline or separate experiment class; delegates metrics to 012–015 | **Binding; current public UI still needs migration** |
| [010 — cfe-lab/MiCall read-only](010-upstream-micall-read-only.md) | Never push anything or create/modify PRs on `cfe-lab/MiCall`; allow fetch/read only, guard all push/PR destinations | **Binding immediately** |
| [011 — fork MiCall provenance and immutable base](011-ottojung-micall-fork-provenance.md) | Seven source-pinned fork integrations share an **unmodifiable** MiCall base; bugs are reported, never fixed in MiCall | **Binding; no baseline changes permitted** |
| [012 — comprehensive assembler diagnostics](012-assembler-diagnostic-metrics.md) | Final MiCall quality, depth/read-support, mapping, contig structure, runtime/resources, errors, provenance and comparable missingness for every tool | **Required; full publication incomplete** |
| [013 — SAM/CIGAR soft clipping](013-alignment-soft-clipping.md) | Clipped reads, events, bases, left/right clips, counts and densities; distinct from `nuc.csv` clips | **Required; all-tool capture/public presentation incomplete** |
| [014 — exact read coverage](014-exact-read-coverage.md) | Two distinct per-base exact-read-match coverage tracks, full-span and 70-base-end-trimmed; distributions, zero breadth and provenance | **Required; current sidecars expose only full-span counts** |
| [015 — directed all-pairs Ψ](015-pairwise-psi-dominance.md) | Proof-backed all-r alignment/runtime/joint dominance matrix with incomplete, disproven, unresolved and self states | Public matrix available with incomplete/failure states; full seven-way proof cannot pass given genuine terminal failures |
| [016 — dedicated assembler branches and images](016-dedicated-assembler-branches-and-containers.md) | One dedicated fork branch, tool-only image and unique digest per assembler with identical MiCall baseline and exact-commit provenance | **Seven dedicated remote branches and separately built images verified; first seven-way MiCall smoke passed; full expanded gate pending** |
| [017 — reference-based MiCall remap](017-reference-based-remap-comparator.md) | Add ordinary reference-based reconstruction to both cohorts as a diagnostic comparison method, without any private acceptance effect | **Binding; execution and publication pending** |

| [018 — no free-space admission](018-no-free-space-admission.md) | No available-space checks or thresholds may gate benchmark execution or builds; independent cleanup and actual I/O error handling remain | **Binding immediately; remove all runtime and admission checks** |

| [019 — exactly two fast CI jobs](019-two-fast-ci-jobs.md) | Rust and Python only; each strictly under 60 seconds on hosted CI, including setup, lint and tests | **Binding; implemented and verified under 60 seconds on hosted CI** |
| [020 — minimal canonical test suites](020-minimal-canonical-test-suites.md) | All necessary tests in their canonical repository suites, no out-of-suite tests or redundant slow work | **Binding; minimal canonical suites implemented and verified** |

| [021 — alignment and RAM qualification](021-alignment-ram-qualification.md) | Strict all-r weighted P0 / unweighted P1 covered alignment; 17-tool per-truth synthetic admission; complete-row RAM bounds/dominance; incomplete RAM deferred to P3 | **Binding now; P0 reopened; P1 deferred; historical timing and alignment floors superseded** |

| [022 — opt-in benchmark artifact retention](022-opt-in-benchmark-artifact-retention.md) | Explicit per-arm allowlist, sealed metric evidence, standalone historical cleanup | **Binding; no generic file extension retention** |

## Rules for changes and claims

- **Score the right output.** The biological reconstruction target is
  MiCall's **final MAX sequences** and every required ≥15%-abundant synthetic truth, not the assembler's raw contigs.
  Standalone de novo genome fraction, completeness and haplotype recovery
  are diagnostics, not additional gates. Ivanka may validly emit no contigs,
  but MiCall's mandatory end-to-end gates must still pass.
- **Apply explicit supersession.** Intent 021 replaces the historical IVA-only
  and runtime gates with the current seven-way numerical checks. A Rust-only
  rewrite must still satisfy scientific reference blindness and the numerical
  conditions. Architectural compliance alone is not a numerical pass.
- **Distinguish evidence from intent.** The old alpha.2 passing image
  used a Python wrapper and cannot establish 001/002. The tagged
  Rust-only alpha.3 and later **v0.1.0-alpha.4** each have independently
  recorded original 198-case results; the latter source-attested 662-case
  evaluation preserves **198/198 native physical Ivanka successes and strict
  all-r Ψ PASS against IVA**, but still fails full expanded qualification.
  Each tagged version and its evidence remains immutable.
- **No benchmark leakage.** Real-data tuning does not constitute independent
  held-out validation. Preserve provenance and report negative results.
- **Benchmark infrastructure is also a requirement.** The canonical
  comparison must be reproducible through Assembler Bench and openly
  reviewable under the deployed `/bench/` GitHub Pages route; an
  unpublished local CSV/JSON report is not sufficient.
- **No grandfathering synthetic truth.** A historical run on arbitrary
  random genomes is diagnostic evidence, **not a qualifying cohort**
  under Intent 008. A replacement source-pinned mixed-virus cohort must be generated
  and independently validated before use in the strict expanded gate.
- **Never mutate MiCall in the benchmark, including the fork.**
  The MiCall clinical base and its seven pinned integration images are
  frozen without exception; do not fix even known MiCall bugs, rebuild
  patched images or silently swap commits. Upstream `cfe-lab/MiCall`
  additionally remains strictly read-only. The fork is the source of
  the *existing* pinned integrations, not permission to change them.
  See the [binding base policy](../bench/frozen-micall-base.md).
- **MiCall images must originate from the fork.** Build from
  exact committed `ottojung/MiCall` revisions, not ad hoc runtime
  patching; the public Bench must link to precise fork commits.
- **Metric contracts are independent and cumulative.** Intent 009 now
  covers the tool-neutral interface; 012 covers general diagnostics,
  013 CIGAR clipping, 014 exact perfect-read coverage and 015 directed
  signed-power Ψ dominance. No requirement was removed by splitting
  the old combined document; all four specialized measurements/visuals
  are mandatory for the public Bench.
- **Keep existing contributor safeguards.** The timeless-comment rule,
  50 nonblank noncomment Rust lines per file, at most 10 entries per Rust
  directory, sibling-only imports, default rustfmt, stricter CI lints,
  AGPLv3 license, read-pair provenance and unmodified source data remain
  in force as specified in [AGENTS.md](../../AGENTS.md) and the
  [testing procedure](../testing-improvement-procedure.md).

The authoritative technical procedures remain
[the assembly objective](../assembly-objective.md),
[the physical benchmark procedure](../testing-improvement-procedure.md),
and [the expanded benchmark](../../benchmarks/expanded/README.md).
The public benchmark site requirement is specified independently in
[Intent 007](007-assembler-bench.md).
