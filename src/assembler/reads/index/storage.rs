use super::{scan, Hit};
use std::collections::HashMap;
use std::ops::Range;

mod narrow;
#[cfg(test)]
mod tests;
mod wide;

// Most libraries fit in 32-bit hit offsets. Retain the old wide representation
// for inputs exceeding that range, rather than imposing a new CLI limit.
enum Ranges {
    Narrow(HashMap<u64, Range<u32>>),
    Wide(HashMap<u64, Range<usize>>),
}

pub(crate) struct HitIndex {
    ranges: Ranges,
    hits: Vec<Hit>,
}

impl Default for HitIndex {
    fn default() -> Self {
        Self {
            ranges: Ranges::Narrow(HashMap::new()),
            hits: Vec::new(),
        }
    }
}

impl HitIndex {
    pub(super) fn build(seqs: &[Vec<u8>]) -> Self {
        Self::with_limit(seqs, u32::MAX)
    }
    fn with_limit(seqs: &[Vec<u8>], limit: u32) -> Self {
        narrow::build(seqs, limit).unwrap_or_else(|| wide::build(seqs))
    }

    pub(crate) fn get(&self, key: &u64) -> Option<&[Hit]> {
        let range = match &self.ranges {
            Ranges::Narrow(map) => map.get(key).map(|r| r.start as usize..r.end as usize),
            Ranges::Wide(map) => map.get(key).cloned(),
        }?;
        Some(&self.hits[range])
    }

    pub(crate) fn len(&self) -> usize {
        match &self.ranges {
            Ranges::Narrow(map) => map.len(),
            Ranges::Wide(map) => map.len(),
        }
    }
}
