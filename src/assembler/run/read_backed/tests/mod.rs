use super::{
    detect, index, island, period, ranking, rolling_canonical_kmers, scoring, tiling, trimming,
    windows, Reads,
};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;

pub(super) fn path(seed: u64, len: usize) -> Vec<u8> {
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

pub(super) fn reads_with(paths: &[Vec<u8>]) -> Reads {
    let mut seed_counts = HashMap::new();
    for seq in paths {
        for key in rolling_canonical_kmers(seq) {
            seed_counts.insert(key, 10);
        }
    }
    Reads {
        seqs: Vec::new(),
        index: HashMap::new(),
        seed_counts,
        max_read_len: 160,
        overlength_rejections: Cell::new(0),
        overhang_cache: RefCell::new(HashMap::new()),
    }
}

mod final_output_cases;
mod final_output_helpers;
mod period_cases;
mod private_evidence_cases;
mod ranking_cases;
mod tiling_cases;
mod trimming_cases;
