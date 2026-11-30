use super::{scan, HashMap, Hit, HitIndex, Range, Ranges};

// Keep the original machine-sized index as the exact overflow fallback.
pub(super) fn build(seqs: &[Vec<u8>]) -> HitIndex {
    let mut ranges = HashMap::<u64, Range<usize>>::new();
    scan::scan(seqs, |key, _| ranges.entry(key).or_default().end += 1);
    let mut total = 0usize;
    for range in ranges.values_mut() {
        let count = range.end;
        *range = total..total;
        total += count;
    }
    let mut hits = vec![Hit { read: 0, pos: 0 }; total];
    scan::scan(seqs, |key, hit| {
        let range = ranges.get_mut(&key).expect("first pass counts every hit");
        hits[range.end] = hit;
        range.end += 1;
    });
    HitIndex {
        ranges: Ranges::Wide(ranges),
        hits,
    }
}

#[cfg(test)]
impl HitIndex {
    pub(crate) fn from_entries(entries: HashMap<u64, Vec<Hit>>) -> Self {
        let mut ranges = HashMap::new();
        let mut hits = Vec::new();
        for (key, row) in entries {
            let start = hits.len();
            hits.extend(row);
            ranges.insert(key, start..hits.len());
        }
        Self {
            ranges: Ranges::Wide(ranges),
            hits,
        }
    }
}
