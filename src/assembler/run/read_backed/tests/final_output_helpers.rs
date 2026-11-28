//! Truth-free fixtures for final-output monotonicity tests.
use super::{path, rolling_canonical_kmers, Reads};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;

pub(super) fn decorated(seed: u64, len: usize, key: &[u8], copies: usize) -> Vec<u8> {
    let mut seq = path(seed, len);
    let stride = len / (copies + 1);
    for index in 1..=copies {
        let at = index * stride;
        seq[at..at + key.len()].copy_from_slice(key);
    }
    seq
}

pub(super) fn reads_for(keys: &[Vec<u8>]) -> Reads {
    let (mut seqs, mut counts) = (Vec::new(), HashMap::new());
    for key in keys {
        for _ in 0..4 {
            seqs.extend([key.clone(), Vec::new(), key.clone(), Vec::new()]);
        }
        for word in rolling_canonical_kmers(key) {
            counts.insert(word, 10);
        }
    }
    Reads {
        seqs,
        index: HashMap::new(),
        seed_counts: counts,
        max_read_len: 160,
        overlength_rejections: Cell::new(0),
        overhang_cache: RefCell::new(HashMap::new()),
    }
}
