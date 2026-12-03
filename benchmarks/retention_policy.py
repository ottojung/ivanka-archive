"""The only opt-in list of files permitted in a terminal benchmark arm.

Changes require an explicit scientific or provenance justification. Paths are
relative to the arm, not to the campaign or its immutable input dataset.
"""
from pathlib import PurePosixPath
import re

POLICY = "ivanka.benchmark.retained-files.v1"

# score_outputs and diagnostic_metrics: immutable output hashes, coverage,
# contig burden, depth, clips, concordance and exact coverage. Alignment and
# P0 weighting use conseq*, nuc and remap_counts. remap_conseq is also consumed
# by the shared-unphased observation tools.
TABLES = frozenset("""
conseq.csv conseq_all.csv contigs.csv unstitched_contigs.csv stitched_contigs.csv
genome_coverage.csv genome_concordance.csv remap_counts.csv coverage_summary.csv
concordance.csv nuc.csv amino.csv insertions.csv coverage_scores.csv
multimap_depth.csv unique_aligned_fragments.csv exact_coverage.csv clipping.csv
remap_conseq.csv
""".split())
# MiCall may emit distinct collated and scratch versions. Do not overwrite
# either scientific version. This expansion is bounded by TABLES.
SCIENTIFIC = TABLES | frozenset("scratch_" + n for n in TABLES)

# Exact names produced/consumed by benchmark controllers and historical
# receipt readers; no arbitrary JSON/log suffixes or complete directories.
RECORDS = frozenset("""
bad_cycles.csv argv.json case.json execution.json receipt.json retention.json
terminal_evidence.json terminal_evidence.json.sha256 timing.json timer.json
micall_internal_timing.json exact_coverage.json outcome.json
mapping_diagnostics.json mapping_diagnostics.json.sha256
authorization.json watchdog-checker.json plan.json preflight.json
guarded-execution.json posthoc-score.json pilot-result.json pilot-retention.json
podman.log podman.stdout.log podman.stderr.log launcher.log stdout.log stderr.log
launcher.stdout.log launcher.stderr.log container.log
scratch-archive-attestation.json scratch-retention-receipt.json
historical_scratch_archive.json historical_scratch_archive.json.sha256
historical_scratch_deletion.json historical_scratch_deletion.json.sha256
founder-disposable-scratch-deletion.json founder-disposable-scratch-deletion.json.sha256
interrupted-sam-archive.json interrupted-sam-archive.json.sha256
canonical_infrastructure_scratch_archive.json canonical_infrastructure_scratch_archive.json.sha256
""".split())
NATIVE_FILES = frozenset({"contigs.fasta", "seeds.fasta", "assembler.log"})
LOG_NAMES = frozenset({"launcher.stdout.log", "launcher.stderr.log",
                       "container.log", "timing.json", "stdout.log", "stderr.log"})
CODECS = (".zst", ".gz", ".bz2", ".xz", ".zst.meta.json")


def allowed(path):
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts:
        return False
    parts = p.parts
    if len(parts) == 1:
        name = parts[0]
        return (name in RECORDS or name in SCIENTIFIC
                or any(name.endswith(s) and name[:-len(s)] in SCIENTIFIC
                       for s in CODECS))
    if len(parts) == 2:
        parent, name = parts
        return ((re.fullmatch(r"assembly_[A-Za-z0-9_.-]+", parent) is not None
                 and name in NATIVE_FILES)
                or (parent == "logs" and name in LOG_NAMES))
    return False
