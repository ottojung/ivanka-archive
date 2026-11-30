mod choose;
use super::{rc, represent, rolling_canonical_kmers};
use std::collections::HashSet;

/// Caller excludes protected seeds; every replaced sequence stays intact.
/// Every accepted extension strictly enlarges the represented key set.
pub(super) fn extend(
    contigs: &mut [Vec<u8>],
    represented: &mut HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
) {
    while let Some(choice) = choose::best(contigs, represented, candidates) {
        eprintln!(
            "IVANKA_NATIVE_FRAGMENT_EXTENDED old_len={} new_len={} distinct_new_kmers={}",
            contigs[choice.slot].len(),
            choice.seq.len(),
            choice.gain
        );
        represent::cover(represented, &choice.seq);
        contigs[choice.slot] = choice.seq;
    }
}
