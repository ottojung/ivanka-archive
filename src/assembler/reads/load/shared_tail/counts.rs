use super::{base_index, mate, Pair, ANCHOR, K};
use std::collections::HashMap;
pub(super) fn end_counts(sample: &[Pair], side: usize) -> HashMap<[u8; ANCHOR], usize> {
    let mut counts = HashMap::new();
    for pair in sample {
        let read = mate(pair, side);
        if read.len() < K + ANCHOR {
            continue;
        }
        let suffix = &read[read.len() - ANCHOR..];
        if suffix.iter().all(|&b| base_index(b).is_some()) {
            let key: [u8; ANCHOR] = suffix.try_into().expect("fixed suffix width");
            *counts.entry(key).or_insert(0) += 1;
        }
    }
    counts
}

pub(super) fn preceding(sample: &[Pair], side: usize, tail: &[u8]) -> ([usize; 4], usize) {
    let mut counts = [0; 4];
    let mut total = 0;
    for pair in sample {
        let read = mate(pair, side);
        if read.len() < K + tail.len() || !read.ends_with(tail) {
            continue;
        }
        total += 1;
        if let Some(i) = base_index(read[read.len() - tail.len() - 1]) {
            counts[i] += 1;
        }
    }
    (counts, total)
}
