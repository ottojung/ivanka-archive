use super::{canonical_kmer, Entry, K};
use std::collections::HashSet;

pub(super) fn count(group: &[usize], sequence: &[u8], keys: &HashSet<u64>) -> Option<usize> {
    let supported = group
        .iter()
        .filter_map(|&i| canonical_kmer(&sequence[i..i + K]))
        .collect::<HashSet<_>>();
    let novel = supported.difference(keys).count();
    (novel >= 500 && novel * 100 >= supported.len() * 95).then_some(novel)
}

pub(super) fn keys(entries: &[Entry]) -> HashSet<u64> {
    entries
        .iter()
        .flat_map(|(_, seq)| seq.windows(K))
        .filter_map(canonical_kmer)
        .collect()
}
