mod choose;
pub(super) mod evidence;
use super::{rc, represent, rolling_canonical_kmers, Reads};
use std::collections::HashSet;

/// Check an unambiguous original-pair/direct-read witness and local support
/// before extending. The existing selection rank is not altered.
pub(super) fn verified(
    contigs: &mut [Vec<u8>],
    represented: &mut HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
    reads: &Reads,
) {
    let eligible = evidence::eligible(contigs, candidates, reads);
    extend(contigs, represented, &eligible);
}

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
