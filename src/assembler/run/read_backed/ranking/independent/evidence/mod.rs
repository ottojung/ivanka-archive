use super::{placement::Index, Reads};
mod support;
use std::collections::HashMap;
pub(super) use support::PairEvidence;

// Deduplicate by both canonical read sequences, regardless of mate order.
// OR valid observed placement masks so orientation duplicates vote only once.
// Only complete uniquely placed mates can set a candidate bit.
pub(super) fn collect(
    contigs: &[Vec<u8>],
    reads: &Reads,
    eligible: &[bool],
    primary: Option<(usize, &[u8])>,
) -> PairEvidence {
    let indexes: Vec<_> = contigs
        .iter()
        .zip(eligible)
        .enumerate()
        .map(|(i, (s, &yes))| {
            yes.then(|| {
                Index::new(
                    primary
                        .filter(|(p, _)| *p == i)
                        .map_or(s.as_slice(), |(_, seq)| seq),
                )
            })
        })
        .collect();
    let mut distinct = HashMap::new();
    for pair in reads.seqs.as_chunks::<4>().0.iter().take(80_000) {
        let a = pair[0].as_slice().min(pair[1].as_slice());
        let b = pair[2].as_slice().min(pair[3].as_slice());
        let identity = (a.min(b), a.max(b));
        let (mut mask, mut compatible) = (0u16, 0u16);
        for (i, index) in indexes.iter().enumerate() {
            if let Some(idx) = index {
                let exact = idx.paired(pair);
                if exact {
                    mask |= 1 << i;
                }
                if exact || (primary.is_some() && idx.compatible(pair)) {
                    compatible |= 1 << i;
                }
            }
        }
        let entry = distinct.entry(identity).or_insert((0u16, 0u16));
        entry.0 |= mask;
        entry.1 |= compatible;
    }
    let (unique, compatible) = distinct.into_values().unzip();
    PairEvidence { unique, compatible }
}
