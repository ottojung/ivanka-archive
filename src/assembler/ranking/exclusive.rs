//! Reference-blind evidence of distinct loci, never a phase claim.

use super::{rolling_canonical_kmers, HashMap, HashSet};

pub(crate) const EXCLUSIVE_EVIDENCE_FLOOR: usize = 128;
const MIN_EXCLUSIVE_SUPPORT: u32 = 3;

/// Count DISTINCT canonical keys absent from retained contigs and sampled in
/// the original reads at least three times. Repeated copies count once.
pub(super) fn exclusive_support(
    seq: &[u8],
    represented: &HashSet<u64>,
    sampled: &HashMap<u64, u32>,
) -> usize {
    let mut unique = HashSet::new();
    for key in rolling_canonical_kmers(seq) {
        if !represented.contains(&key)
            && sampled
                .get(&key)
                .is_some_and(|&v| v >= MIN_EXCLUSIVE_SUPPORT)
        {
            unique.insert(key);
        }
    }
    unique.len()
}

/// Short shadowed fragments keep the strict rule; only equal-length
/// high-overlap candidates may use the distinct-key floor.
pub(super) fn withhold(
    is_seed: bool,
    valid: usize,
    shared: usize,
    short_shadow: bool,
    exclusive: usize,
) -> bool {
    let high_overlap = !is_seed && valid > 0 && shared * 20 >= valid * 19;
    (high_overlap && exclusive < EXCLUSIVE_EVIDENCE_FLOOR)
        || (!is_seed && valid > 0 && short_shadow)
}
