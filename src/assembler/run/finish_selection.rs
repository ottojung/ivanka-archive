use super::{
    select_supported_contigs, select_supported_contigs_with_kmers, select_with_read_evidence, Reads,
};

type Selection = (Vec<Vec<u8>>, Vec<(Vec<u8>, usize)>, usize);

/// The existing seeded native path keeps strict C selection. Unseeded
/// ordinary assembly retains the window candidate's base-anchored paths.
/// Audit mode retains its separate read-evidence selection.
pub(super) fn select(
    contigs: Vec<Vec<u8>>,
    support: Vec<usize>,
    max: usize,
    protected: usize,
    reads: &Reads,
    audit: bool,
    seeded: bool,
) -> Selection {
    if audit {
        let (selected, audit) = select_supported_contigs_with_kmers(
            contigs,
            support,
            max,
            protected,
            &reads.seed_counts,
        );
        (selected, audit, usize::MAX)
    } else if seeded {
        let selected = select_supported_contigs(contigs, support, max, protected);
        (selected, Vec::new(), usize::MAX)
    } else {
        let (selected, anchor) =
            select_with_read_evidence(contigs, support, max, protected, &reads.seed_counts);
        (selected, Vec::new(), anchor)
    }
}
