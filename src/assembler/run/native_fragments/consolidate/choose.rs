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

/// Rank by number of redundant slots, distinct novel keys, then pair support.
/// Strict improvement leaves exact ties in original candidate order.
pub(super) fn best(
    contigs: &[Vec<u8>],
    represented: &HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
    protected: usize,
) -> Option<Choice> {
    let mut best: Option<Choice> = None;
    for (seq, support) in candidates {
        let reverse = rc(seq);
        let reversible = rc(&reverse) == *seq;
        let slots: Vec<_> = contigs
            .iter()
            .enumerate()
            .skip(protected)
            .filter_map(|(i, old)| {
                (contains(seq, old) || (reversible && contains(&reverse, old))).then_some(i)
            })
            .collect();
        if slots.len() < 2 {
            continue;
        }
        let gain = rolling_canonical_kmers(seq)
            .filter(|k| !represented.contains(k))
            .collect::<HashSet<_>>()
            .len();
        let merit = (slots.len() - 1, gain, *support);
        if best.as_ref().is_none_or(|b| merit > b.merit) {
            let seq = if contains(seq, &contigs[slots[0]]) {
                seq.clone()
            } else {
                reverse
            };
            best = Some(Choice { slots, seq, merit });
        }
    }
    best
}
