use super::{rolling_canonical_positions, Hits};
use std::collections::hash_map::Entry;

const MAX_PLACEMENTS: usize = 8;

/// An odd-length DNA word has no reverse-complement palindrome. The old
/// two-orientation table stored identical location lists for both keys.
/// Keep one canonical key and discard exactly the same over-cap identities.
pub(crate) fn build(contigs: &[Vec<u8>]) -> Hits {
    let mut index = Hits::new();
    for (candidate, sequence) in contigs.iter().enumerate() {
        for (position, key) in rolling_canonical_positions(sequence) {
            match index.entry(key) {
                Entry::Vacant(entry) => {
                    entry.insert(vec![(candidate, position)]);
                }
                Entry::Occupied(mut entry) => {
                    let loci = entry.get_mut();
                    if loci.len() == MAX_PLACEMENTS {
                        // The empty list is a tombstone: no later occurrence
                        // can make this identity informative again.
                        *loci = Vec::new();
                    } else if !loci.is_empty() {
                        loci.push((candidate, position));
                    }
                }
            }
        }
    }
    index.retain(|_, loci| !loci.is_empty());
    index
}
