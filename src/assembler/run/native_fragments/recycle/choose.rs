use super::{rc, rolling_canonical_kmers};
use std::collections::HashSet;

pub(super) struct Choice {
    pub(super) slots: Vec<usize>,
    pub(super) seq: Vec<u8>,
    merit: (usize, usize, usize),
}

fn contains(haystack: &[u8], needle: &[u8]) -> bool {
    !needle.is_empty() && haystack.windows(needle.len()).any(|w| w == needle)
}

/// Use one orientation for the entire replacement, not one per old contig.
pub(super) fn slots(contigs: &[Vec<u8>], seq: &[u8], protected: usize) -> Vec<usize> {
    contigs
        .iter()
        .enumerate()
        .skip(protected)
        .filter_map(|(i, old)| contains(seq, old).then_some(i))
        .collect()
}

/// Rank by removed slots, distinct novel keys, then local support floor.
pub(super) fn best(
    contigs: &[Vec<u8>],
    represented: &HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
    protected: usize,
) -> Option<Choice> {
    let mut best: Option<Choice> = None;
    for (seq, support) in candidates {
        for s in [seq.clone(), rc(seq)] {
            let covered = slots(contigs, &s, protected);
            if covered.len() < 2 {
                continue;
            }
            let gain = rolling_canonical_kmers(&s)
                .filter(|k| !represented.contains(k))
                .collect::<HashSet<_>>()
                .len();
            let merit = (covered.len() - 1, gain, *support);
            if best.as_ref().is_none_or(|b| merit > b.merit) {
                best = Some(Choice {
                    slots: covered,
                    seq: s,
                    merit,
                });
            }
        }
    }
    best
}
