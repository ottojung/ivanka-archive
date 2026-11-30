//! Suppress only locally rare, single-substitution contained alternatives.
use super::{shadow, HashMap};

pub(super) fn flags(
    contigs: &[Vec<u8>],
    seeds: &[Vec<u8>],
    counts: &HashMap<u64, u32>,
) -> Vec<bool> {
    let seed_shadow: Vec<_> = contigs
        .iter()
        .map(|s| shadow::low_abundance(s, seeds, counts))
        .collect();
    let parents: Vec<Vec<usize>> = contigs
        .iter()
        .enumerate()
        .map(|(i, s)| {
            contigs
                .iter()
                .enumerate()
                .filter_map(|(j, t)| (i != j && shadow::rare_against(s, t, counts)).then_some(j))
                .collect()
        })
        .collect();
    // Do not remove a path on the strength of a parent that will itself
    // disappear. In particular, do not chain single-SNV suppressions.
    parents
        .iter()
        .enumerate()
        .map(|(i, ps)| {
            seed_shadow[i] || ps.iter().any(|&j| !seed_shadow[j] && parents[j].is_empty())
        })
        .collect()
}

#[cfg(test)]
#[cfg(test)]
use super::canonical_kmer;
#[cfg(test)]
mod tests;
