use super::{rc, represent, rolling_canonical_kmers, Reads};
use std::collections::HashSet;

mod choose;
mod evidence;
#[cfg(test)]
mod tests;
#[cfg(test)]
use super::{reads, sequence};

/// One original-pair witness may carry several already selected non-seed
/// paths. Preserve every old base by containment, retain supplied seeds, and
/// replace the earliest covered slot. No new gap, overlap or reference guess.
pub(super) fn verified(
    contigs: &mut Vec<Vec<u8>>,
    represented: &mut HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
    protected: usize,
    reads: &Reads,
) {
    let eligible = evidence::eligible(contigs, candidates, protected, reads);
    apply(contigs, represented, &eligible, protected);
}

fn apply(
    contigs: &mut Vec<Vec<u8>>,
    represented: &mut HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
    protected: usize,
) {
    while let Some(choice) = choose::best(contigs, represented, candidates, protected) {
        let first = choice.slots[0];
        represent::cover(represented, &choice.seq);
        contigs[first] = choice.seq;
        for &slot in choice.slots[1..].iter().rev() {
            contigs.remove(slot);
        }
        eprintln!(
            "IVANKA_NATIVE_FRAGMENT_CONSOLIDATED removed={}",
            choice.slots.len() - 1
        );
    }
}
