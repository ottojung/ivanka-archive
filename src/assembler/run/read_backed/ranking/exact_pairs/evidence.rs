use super::{placement::Index, Reads};
use std::collections::HashSet;

// Deduplicate the original sequence pair, including its reverse orientation.
// Only complete uniquely placed mates can set a candidate bit.
pub(super) fn masks(contigs: &[Vec<u8>], reads: &Reads, eligible: &[bool]) -> Vec<u16> {
    let indexes: Vec<_> = contigs
        .iter()
        .zip(eligible)
        .map(|(s, &yes)| yes.then(|| Index::new(s)))
        .collect();
    let mut distinct = HashSet::new();
    let mut masks = Vec::new();
    for pair in reads.seqs.as_chunks::<4>().0.iter().take(80_000) {
        let identity =
            (pair[0].as_slice(), pair[2].as_slice()).min((pair[3].as_slice(), pair[1].as_slice()));
        if !distinct.insert(identity) {
            continue;
        }
        let mut mask = 0u16;
        for (i, index) in indexes.iter().enumerate() {
            if index.as_ref().is_some_and(|idx| idx.paired(pair)) {
                mask |= 1 << i;
            }
        }
        masks.push(mask);
    }
    masks
}
