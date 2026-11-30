//! Count exactly the supported, stride-sampled equal-key pairs by distance.
use super::STRIDE;
use std::collections::HashMap;

pub(super) fn strongest(
    keys: &[u64],
    floor: usize,
    end: usize,
    supported: impl Fn(u64) -> bool,
) -> Option<(usize, usize)> {
    if floor >= end {
        return None;
    }
    let mut positions: HashMap<u64, Vec<usize>> = HashMap::new();
    for (i, &key) in keys.iter().enumerate() {
        if supported(key) {
            positions.entry(key).or_default().push(i);
        }
    }
    let mut counts = vec![0; end - floor];
    for group in positions.values() {
        vote(group, floor, end, &mut counts);
    }
    // Scan in ascending distance so a support tie keeps the shortest period.
    let mut best = None;
    for (offset, count) in counts.into_iter().enumerate() {
        let support = count * STRIDE;
        if support >= 128 && best.is_none_or(|(_, s)| support > s) {
            best = Some((offset + floor, support));
        }
    }
    best
}

fn vote(group: &[usize], floor: usize, end: usize, counts: &mut [usize]) {
    for &i in group.iter().filter(|&&i| i % STRIDE == 0) {
        let first = group.partition_point(|&j| j < i + floor);
        let last = group.partition_point(|&j| j < i + end);
        for &j in &group[first..last] {
            counts[j - i - floor] += 1;
        }
    }
}
