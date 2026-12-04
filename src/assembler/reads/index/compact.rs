use super::{visit_hits, Hit};
use std::collections::HashMap;

#[derive(Default)]
struct Bucket {
    start: usize,
    len: usize,
}

#[derive(Default)]
pub(crate) struct ReadIndex {
    buckets: HashMap<u64, Bucket>,
    hits: Vec<Hit>,
}

impl ReadIndex {
    pub(crate) fn get(&self, key: &u64) -> Option<&[Hit]> {
        let bucket = self.buckets.get(key)?;
        Some(&self.hits[bucket.start..bucket.start + bucket.len])
    }

    pub(crate) fn len(&self) -> usize {
        self.buckets.len()
    }
}

pub(in crate::assembler::reads) fn build_index(seqs: &[Vec<u8>]) -> ReadIndex {
    let mut index = ReadIndex::default();
    visit_hits(seqs, |key, _| {
        index.buckets.entry(key).or_default().len += 1
    });
    let mut total = 0usize;
    for bucket in index.buckets.values_mut() {
        bucket.start = total;
        total = total
            .checked_add(bucket.len)
            .expect("read index size overflow");
        bucket.len = 0;
    }
    index.hits = vec![Hit { read: 0, pos: 0 }; total];
    // Revisit in the original order so every bucket has exactly the same
    // ordered hits as the old Vec-per-key representation.
    visit_hits(seqs, |key, hit| {
        let bucket = index.buckets.get_mut(&key).expect("counted key");
        index.hits[bucket.start + bucket.len] = hit;
        bucket.len += 1;
    });
    index
}

#[cfg(test)]
mod tests;
