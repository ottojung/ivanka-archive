use super::{scan, HashMap, Hit, HitIndex, Range, Ranges};

// Count and allocate directly in the narrow representation; do not allocate
// a second wide map at peak. Every cursor increment is bounded by total.
pub(super) fn build(seqs: &[Vec<u8>], limit: u32) -> Option<HitIndex> {
    let mut ranges = HashMap::<u64, Range<u32>>::new();
    let mut total = 0u32;
    let mut overflow = false;
    scan::scan(seqs, |key, _| {
        if total == limit {
            overflow = true;
        } else {
            ranges.entry(key).or_default().end += 1;
            total += 1;
        }
    });
    if overflow {
        return None;
    }
    let mut offset = 0u32;
    for range in ranges.values_mut() {
        let count = range.end;
        *range = offset..offset;
        offset += count;
    }
    let mut hits = vec![Hit { read: 0, pos: 0 }; total as usize];
    scan::scan(seqs, |key, hit| {
        let range = ranges.get_mut(&key).expect("first pass counts every hit");
        hits[range.end as usize] = hit;
        range.end += 1;
    });
    Some(HitIndex {
        ranges: Ranges::Narrow(ranges),
        hits,
    })
}
