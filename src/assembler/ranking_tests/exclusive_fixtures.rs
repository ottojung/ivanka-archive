use super::*;
use std::collections::HashMap;

pub(super) fn sequence_with_seed(len: usize, seed: u64) -> Vec<u8> {
    let mut x = seed;
    (0..len)
        .map(|_| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            b"ACGT"[(x & 3) as usize]
        })
        .collect()
}

pub(super) fn sequence(len: usize) -> Vec<u8> {
    sequence_with_seed(len, 0x9e3779b97f4a7c15u64)
}

pub(super) fn sample(seq: &[u8], depth: u32, sampled: &mut HashMap<u64, u32>) {
    for k in seq.windows(K).filter_map(super::ranking::canonical_kmer) {
        sampled.insert(k, depth);
    }
}

pub(super) fn sampled() -> HashMap<u64, u32> {
    HashMap::new()
}
