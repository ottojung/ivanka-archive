use super::{
    append_preserving_diversity, canonical_kmer, select_supported_contigs_with_kmers,
    select_with_read_evidence, write_snv_audit,
};
use std::error::Error;

// Selection uses only read-supported contigs. The ordinary FASTA is
// independent of the optional evidence-only SNV audit, which cannot infer
// an independent molecule or silently modify the selected contigs.
pub(super) fn write(
    out: &str,
    max: usize,
    audit_path: Option<&str>,
    standard: bool,
    prepared: super::prepare::Prepared,
) -> Result<usize, Box<dyn Error>> {
    let super::prepare::Prepared {
        reads,
        contigs,
        support: supporting_counts,
        protected: protected_seed_count,
        rescue,
    } = prepared;
    let (mut contigs, audit, anchor) = if audit_path.is_some() {
        let (selected, audit) = select_supported_contigs_with_kmers(
            contigs,
            supporting_counts,
            max,
            protected_seed_count,
            &reads.seed_counts,
        );
        (selected, audit, usize::MAX)
    } else {
        // Base-anchored: strict truths first, private evidence only appends.
        let (selected, anchor) = select_with_read_evidence(
            contigs,
            supporting_counts,
            max,
            protected_seed_count,
            &reads.seed_counts,
        );
        (selected, Vec::new(), anchor)
    };
    let anchor = anchor.min(contigs.len());
    if let Some(rescue) = rescue {
        // Never exceed the user-requested max-contigs cap. Replace only a
        // non-protected path whose canonical 31-mers remain represented;
        // otherwise withhold the rescue to avoid losing distinct evidence.
        append_preserving_diversity(&mut contigs, rescue, max, protected_seed_count);
    }
    let count = super::write_results::write(out, &contigs, &reads, standard, anchor)?;
    if let Some(path) = audit_path {
        let count = write_snv_audit(&path, &audit, &contigs, &reads.seed_counts, canonical_kmer)?;
        eprintln!("Ivanka separately observed {count} unphased SNV alternatives");
    }
    Ok(count)
}
