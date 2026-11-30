use super::{shadow, HashMap};
use std::slice;

/// Discard a single-SNV shadow only if another emitted native contig
/// preserves the entire same-length context and has stronger local evidence.
/// A witness that is itself a shadow cannot authorize removal.
pub(super) fn retain(contigs: &[Vec<u8>], kept: &mut Vec<usize>, counts: &HashMap<u64, u32>) {
    let witnesses: Vec<Vec<usize>> = kept
        .iter()
        .map(|&i| {
            kept.iter()
                .enumerate()
                .filter_map(|(j, &other)| {
                    (i != other
                        && contigs[i].len() == contigs[other].len()
                        && shadow::low_abundance(
                            &contigs[i],
                            slice::from_ref(&contigs[other]),
                            counts,
                        ))
                    .then_some(j)
                })
                .collect()
        })
        .collect();
    let mut i = 0;
    kept.retain(|_| {
        let retain = !witnesses[i].iter().any(|&j| witnesses[j].is_empty());
        i += 1;
        retain
    });
}
