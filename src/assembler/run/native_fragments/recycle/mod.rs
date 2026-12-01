use super::{additive, extension, rc, represent, rolling_canonical_kmers, support, Reads};
use std::collections::HashSet;

mod choose;
pub(super) mod refill;
#[cfg(test)]
mod tests;
#[cfg(test)]
use super::tests::{reads, sequence};

/// Preserve the E result. Reuse capacity only if one verified, intact
/// observation contains two nonprotected slots in the same orientation.
pub(super) fn verified(
    contigs: &mut Vec<Vec<u8>>,
    represented: &mut HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
    protected: usize,
    limit: usize,
    reads: &Reads,
) {
    if !candidates.iter().any(|(seq, _)| {
        choose::slots(contigs, seq, protected).len() >= 2
            || choose::slots(contigs, &rc(seq), protected).len() >= 2
    }) {
        return;
    }
    let eligible = extension::evidence::eligible_for(candidates, reads, |_| true);
    apply(contigs, represented, &eligible, protected, limit);
}

fn apply(
    contigs: &mut Vec<Vec<u8>>,
    represented: &mut HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
    protected: usize,
    limit: usize,
) {
    let mut removed = 0;
    while let Some(choice) = choose::best(contigs, represented, candidates, protected) {
        represent::cover(represented, &choice.seq);
        contigs[choice.slots[0]] = choice.seq;
        for &slot in choice.slots[1..].iter().rev() {
            contigs.remove(slot);
            removed += 1;
        }
    }
    if removed > 0 {
        let refilled = additive::fill(contigs, represented, candidates, limit);
        extension::extend(&mut contigs[protected..], represented, candidates);
        eprintln!("IVANKA_NATIVE_FRAGMENT_RECYCLED removed={removed} refilled={refilled}");
    }
}
