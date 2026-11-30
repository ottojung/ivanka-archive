use super::{scan, Hit};
use std::collections::HashMap;
use std::ops::Range;

/// Store the ordered hits for each key in one contiguous allocation. Counting
/// first avoids per-key vector capacity slack and allocation overhead.
#[derive(Default)]
pub(crate) struct HitIndex {
    ranges: HashMap<u64, Range<usize>>,
    hits: Vec<Hit>,
}
impl HitIndex {
    pub(super) fn build(seqs: &[Vec<u8>]) -> Self {
        let mut ranges = HashMap::<u64, Range<usize>>::new();
        scan::scan(seqs, |key, _| ranges.entry(key).or_default().end += 1);
        let mut total = 0usize;
        for range in ranges.values_mut() {
            let count = range.end;
            *range = total..total;
            total += count;
        }
        let mut hits = vec![Hit { read: 0, pos: 0 }; total];
        // Per-key cursor advances in exactly the original scan order.
        scan::scan(seqs, |key, hit| {
            let range = ranges.get_mut(&key).expect("first pass counts every hit");
            hits[range.end] = hit;
            range.end += 1;
        });
        Self { ranges, hits }
    }

    pub(crate) fn get(&self, key: &u64) -> Option<&[Hit]> {
        self.ranges.get(key).map(|r| &self.hits[r.clone()])
    }

    pub(crate) fn len(&self) -> usize {
        self.ranges.len()
    }

    #[cfg(test)]
    pub(crate) fn from_entries(entries: HashMap<u64, Vec<Hit>>) -> Self {
        let mut result = Self::default();
        for (key, hits) in entries {
            let start = result.hits.len();
            result.hits.extend(hits);
            result.ranges.insert(key, start..result.hits.len());
        }
        result
    }
}
